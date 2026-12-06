"""CSV / JSON export helpers."""

from __future__ import annotations

import csv
import io
import json
from typing import Any


def pick_rows(data: dict[str, Any], dataset: str | None = None) -> tuple[str | None, list[dict[str, Any]]]:
    """Return (dataset_name, rows). Objects become a single row. Default: the first list dataset."""
    items = [(k, v) for k, v in (data or {}).items() if not k.startswith("_")]
    if dataset:
        if dataset not in data:
            raise KeyError(f"dataset '{dataset}' not found; available: {[k for k, _ in items]}")
        v = data[dataset]
        return dataset, v if isinstance(v, list) else [v]
    for k, v in items:
        if isinstance(v, list):
            return k, v
    for k, v in items:
        if isinstance(v, dict):
            return k, [v]
    return None, []


def columns(rows: list[dict[str, Any]]) -> list[str]:
    cols: list[str] = []
    for r in rows:
        for k in r:
            if k not in cols:
                cols.append(k)
    return cols


def cell(v: Any) -> Any:
    if isinstance(v, (list, dict)):
        return json.dumps(v, ensure_ascii=False)
    return "" if v is None else v


def rows_to_csv(rows: list[dict[str, Any]]) -> str:
    buf = io.StringIO()
    cols = columns(rows)
    w = csv.DictWriter(buf, fieldnames=cols, extrasaction="ignore")
    w.writeheader()
    for r in rows:
        w.writerow({k: cell(r.get(k)) for k in cols})
    return buf.getvalue()


def rows_to_values(rows: list[dict[str, Any]], header: bool = True) -> list[list[Any]]:
    cols = columns(rows)
    values = [cols] if header else []
    values += [[cell(r.get(k)) for k in cols] for r in rows]
    return values


def parse_csv_inputs(text: str) -> list[dict[str, str]]:
    reader = csv.DictReader(io.StringIO(text.strip()))
    if not reader.fieldnames:
        raise ValueError("CSV needs a header row")
    rows = []
    for r in reader:
        row = {(k or "").strip(): (v or "").strip() for k, v in r.items() if k}
        if any(row.values()):
            rows.append(row)
    return rows


def to_json(obj: Any) -> str:
    return json.dumps(obj, indent=2, ensure_ascii=False, default=str)
