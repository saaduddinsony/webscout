"""Robot definition schema (JSON). A robot is a deterministic list of steps; no LLM is involved at run time."""

from __future__ import annotations

import re
from typing import Annotated, Any, Literal, Union
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .config import SECRET_ENV_PREFIX

# A selector is a Playwright selector string, or a list of fallbacks tried in order.
Selector = Union[str, list[str]]

ROBOT_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class FieldSpec(_Strict):
    """How to read one value. selector=None means the element itself (list items)."""

    selector: Selector | None = None
    attr: str | None = Field(default=None, description="Attribute to read; default is visible text.")
    type: Literal["string", "number", "url", "html"] = "string"
    multiple: bool = False
    required: bool = False


class Paginate(_Strict):
    """next_selector is the "next page" link, or the "load more" button when mode is load_more.

    load_more clicks the button up to max_pages - 1 times (until it disappears or stops adding items)
    and extracts the items once at the end, so rows are not duplicated.
    """

    next_selector: Selector
    max_pages: int = Field(default=5, ge=1, le=1000)
    mode: Literal["auto", "href", "click", "load_more"] = "auto"


class GotoStep(_Strict):
    action: Literal["goto"]
    url: str


class ClickStep(_Strict):
    action: Literal["click"]
    selector: Selector
    wait_for_navigation: bool = False


class FillStep(_Strict):
    action: Literal["fill"]
    selector: Selector
    value: str | None = None
    value_env: str | None = Field(
        default=None,
        description=f"Read the value from an environment variable. Must start with {SECRET_ENV_PREFIX}.",
    )

    @model_validator(mode="after")
    def _one_value(self) -> "FillStep":
        if (self.value is None) == (self.value_env is None):
            raise ValueError("fill needs exactly one of 'value' or 'value_env'")
        if self.value_env is not None and not self.value_env.startswith(SECRET_ENV_PREFIX):
            raise ValueError(f"value_env must start with {SECRET_ENV_PREFIX} (got {self.value_env!r})")
        return self


class PressStep(_Strict):
    action: Literal["press"]
    selector: Selector
    key: str


class SelectStep(_Strict):
    action: Literal["select"]
    selector: Selector
    value: str


class WaitStep(_Strict):
    action: Literal["wait"]
    selector: Selector | None = None
    state: Literal["attached", "visible", "hidden", "detached"] = "visible"
    ms: int | None = Field(default=None, ge=0, le=30000)
    load_state: Literal["load", "domcontentloaded", "networkidle"] | None = None


class ScrollStep(_Strict):
    action: Literal["scroll"]
    times: int = Field(default=1, ge=1, le=50)
    delay_ms: int = Field(default=500, ge=0, le=10000)


class ExtractListStep(_Strict):
    action: Literal["extract_list"]
    name: str
    item_selector: Selector
    fields: dict[str, FieldSpec]
    paginate: Paginate | None = None
    limit: int | None = Field(default=None, ge=1)


class ExtractFieldsStep(_Strict):
    action: Literal["extract_fields"]
    name: str
    fields: dict[str, FieldSpec]


class ScreenshotStep(_Strict):
    action: Literal["screenshot"]
    name: str = "page"
    full_page: bool = True


Step = Annotated[
    Union[
        GotoStep,
        ClickStep,
        FillStep,
        PressStep,
        SelectStep,
        WaitStep,
        ScrollStep,
        ExtractListStep,
        ExtractFieldsStep,
        ScreenshotStep,
    ],
    Field(discriminator="action"),
]


class Robot(_Strict):
    id: str
    name: str
    description: str = ""
    allowed_domains: list[str] = Field(
        default_factory=list,
        description="Hosts this robot may visit (subdomains included). Defaults to the host of inputs.start_url.",
    )
    inputs: dict[str, str] = Field(default_factory=dict, description="Default values for {{placeholders}}.")
    rate_limit_ms: int = Field(default=0, ge=0, description="Extra minimum delay between page loads.")
    steps: list[Step]

    @field_validator("id")
    @classmethod
    def _valid_id(cls, v: str) -> str:
        if not ROBOT_ID_RE.match(v):
            raise ValueError("id must be lowercase letters, digits, '-' or '_' (max 64 chars)")
        return v

    @field_validator("allowed_domains")
    @classmethod
    def _norm_domains(cls, v: list[str]) -> list[str]:
        out = []
        for d in v:
            d = d.strip().lower()
            if "://" in d:
                d = urlparse(d).hostname or ""
            d = d.lstrip(".")
            if d:
                out.append(d)
        return out

    @model_validator(mode="after")
    def _derive_domains(self) -> "Robot":
        if not self.steps:
            raise ValueError("a robot needs at least one step")
        if not self.allowed_domains:
            candidates = [self.inputs.get("start_url", "")]
            candidates += [s.url for s in self.steps if isinstance(s, GotoStep)]
            for c in candidates:
                host = urlparse(c).hostname if c and "{{" not in c else None
                if host:
                    self.allowed_domains = [host.lower()]
                    break
        if not self.allowed_domains:
            raise ValueError("allowed_domains is required when the start URL is a placeholder")
        return self


def robot_json_schema() -> dict[str, Any]:
    return Robot.model_json_schema()


INTERVAL_RE = re.compile(r"^(\d+)\s*([smhd]?)$")


def parse_interval(value: int | str) -> int:
    """Seconds from 300, "300", "15m", "2h" or "1d"."""
    if isinstance(value, int):
        return value
    m = INTERVAL_RE.match(str(value).strip().lower())
    if not m:
        raise ValueError(f"invalid interval {value!r}; use seconds or e.g. 15m, 2h, 1d")
    return int(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}[m.group(2)]


class MonitorSpec(_Strict):
    id: str | None = None
    robot_id: str
    name: str | None = None
    interval: int | str = Field(default="1h", description="Seconds, or 15m / 2h / 1d.")
    inputs: dict[str, str] = Field(default_factory=dict)
    key_fields: list[str] = Field(
        default_factory=list,
        description="Fields that identify a row (e.g. ['url']). With keys, edits show up as 'changed'; "
        "without, a row is matched by all its values.",
    )
    datasets: list[str] | None = Field(default=None, description="Only watch these datasets (default: all).")
    ignore_fields: list[str] = Field(default_factory=list, description="Fields excluded from comparison.")
    webhook_url: str | None = None
    email_to: list[str] = Field(default_factory=list)
    notify_on: Literal["changes", "always", "never"] = "changes"
    enabled: bool = True

    @field_validator("id")
    @classmethod
    def _valid_id(cls, v: str | None) -> str | None:
        if v is not None and not ROBOT_ID_RE.match(v):
            raise ValueError("id must be lowercase letters, digits, '-' or '_' (max 64 chars)")
        return v

    @field_validator("webhook_url")
    @classmethod
    def _http_only(cls, v: str | None) -> str | None:
        if v and urlparse(v).scheme not in ("http", "https"):
            raise ValueError("webhook_url must be http(s)")
        return v

    def interval_seconds(self) -> int:
        return parse_interval(self.interval)


class Workflow(_Strict):
    """List-to-detail: run source_robot, take url_field from each row, run detail_robot once per URL."""

    id: str
    name: str
    source_robot: str
    source_inputs: dict[str, str] = Field(default_factory=dict)
    source_dataset: str | None = Field(default=None, description="Dataset holding the links (default: first list).")
    url_field: str = "url"
    detail_robot: str
    detail_input: str = Field(default="start_url", description="Input name the URL is passed as.")
    limit: int = Field(default=50, ge=1, le=10000)

    @field_validator("id")
    @classmethod
    def _valid_id(cls, v: str) -> str:
        if not ROBOT_ID_RE.match(v):
            raise ValueError("id must be lowercase letters, digits, '-' or '_' (max 64 chars)")
        return v
