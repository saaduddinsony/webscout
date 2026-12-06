"""Row-level change detection between two snapshots of a robot's data."""

from __future__ import annotations

import json
from typing import Any

SINGLE_KEY = "__single__"


def snapshot(data: dict[str, Any], datasets: list[str] | None = None, ignore_fields: list[str] | None = None) -> dict[str, Any]:
    """Normalise run data to {dataset: {"type": "list"|"object", "rows": [...]}}."""
    ignore = set(ignore_fields or [])
    out: dict[str, Any] = {}
    for name, value in (data or {}).items():
        if name.startswith("_") or (datasets and name not in datasets):
            continue
        if isinstance(value, list):
            rows = [{k: v for k, v in r.items() if k not in ignore} if isinstance(r, dict) else {"value": r} for r in value]
            out[name] = {"type": "list", "rows": rows}
        elif isinstance(value, dict):
            out[name] = {"type": "object", "rows": [{k: v for k, v in value.items() if k not in ignore}]}
    return out


def _key(row: dict[str, Any], key_fields: list[str], kind: str) -> str:
    if kind == "object":
        return SINGLE_KEY
    if key_fields:
        return json.dumps([row.get(k) for k in key_fields], ensure_ascii=False, default=str)
    return json.dumps(row, sort_keys=True, ensure_ascii=False, default=str)


def diff(old: dict[str, Any], new: dict[str, Any], key_fields: list[str] | None = None) -> dict[str, Any]:
    key_fields = key_fields or []
    result: dict[str, Any] = {"datasets": {}, "counts": {"added": 0, "removed": 0, "changed": 0}}
    for name in sorted(set(old) | set(new)):
        kind = (new.get(name) or old.get(name))["type"]
        o = {_key(r, key_fields, kind): r for r in (old.get(name) or {}).get("rows", [])}
        n = {_key(r, key_fields, kind): r for r in (new.get(name) or {}).get("rows", [])}
        added = [n[k] for k in n if k not in o]
        removed = [o[k] for k in o if k not in n]
        changed = []
        for k in n:
            if k in o and n[k] != o[k]:
                fields = sorted({f for f in set(o[k]) | set(n[k]) if o[k].get(f) != n[k].get(f)})
                changed.append({"key": None if k == SINGLE_KEY else json.loads(k), "fields": fields,
                                "before": {f: o[k].get(f) for f in fields}, "after": {f: n[k].get(f) for f in fields},
                                "row": n[k]})
        if added or removed or changed:
            result["datasets"][name] = {"added": added, "removed": removed, "changed": changed}
            result["counts"]["added"] += len(added)
            result["counts"]["removed"] += len(removed)
            result["counts"]["changed"] += len(changed)
    result["has_changes"] = any(result["counts"].values())
    return result


def summarize(d: dict[str, Any]) -> str:
    if not d.get("has_changes"):
        return "no changes"
    parts = []
    for name, ch in d["datasets"].items():
        bits = []
        if ch["added"]:
            bits.append(f"+{len(ch['added'])} added")
        if ch["removed"]:
            bits.append(f"-{len(ch['removed'])} removed")
        if ch["changed"]:
            bits.append(f"{len(ch['changed'])} changed")
        parts.append(f"{name}: {', '.join(bits)}")
    return "; ".join(parts)
