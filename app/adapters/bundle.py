"""Evidence bundles: a scenario directory or an uploaded set of files, parsed defensively."""
from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

MAX_UPLOAD_RECORDS = 50_000

# file name -> bundle key
FILES = {
    "logs.jsonl": "logs",
    "metrics.csv": "metrics",
    "deployments.json": "deployments",
    "config_changes.json": "config",
    "repository.json": "repository",
    "tickets.json": "tickets",
    "cloud_resources.json": "cloud_resources",
}


class EvidenceBundle(BaseModel):
    """Raw (untrusted) records per source plus per-file parse errors."""

    records: dict[str, list[dict[str, Any]]] = Field(default_factory=dict)
    errors: dict[str, str] = Field(default_factory=dict)
    origin: str = "local_simulated"
    label: str = ""


def _parse_jsonl(text: str) -> tuple[list[dict[str, Any]], str | None]:
    out: list[dict[str, Any]] = []
    bad = 0
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            obj = json.loads(line)
            if isinstance(obj, dict):
                out.append(obj)
            else:
                bad += 1
        except json.JSONDecodeError:
            bad += 1
    return out, (f"{bad} malformed line(s) skipped" if bad else None)


def _parse_json(text: str) -> list[dict[str, Any]]:
    obj = json.loads(text)  # raises JSONDecodeError on malformed input -> reported as source ERROR
    if isinstance(obj, dict):
        obj = obj.get("items", [obj])
    if not isinstance(obj, list):
        raise ValueError("expected a JSON list of records")
    return [o for o in obj if isinstance(o, dict)]


def _parse_csv(text: str) -> list[dict[str, Any]]:
    return [dict(r) for r in csv.DictReader(io.StringIO(text))]


def bundle_from_texts(files: dict[str, str], *, origin: str, label: str = "") -> EvidenceBundle:
    """Build a bundle from {filename: text}. Unknown files are ignored, bad files are recorded as errors."""
    b = EvidenceBundle(origin=origin, label=label)
    for fname, key in FILES.items():
        if fname not in files:
            continue
        text = files[fname]
        try:
            if fname.endswith(".jsonl"):
                recs, warn = _parse_jsonl(text)
                if warn:
                    b.errors[key] = f"partial: {warn}"
            elif fname.endswith(".csv"):
                recs = _parse_csv(text)
            else:
                recs = _parse_json(text)
            if len(recs) > MAX_UPLOAD_RECORDS:
                b.errors[key] = f"truncated to {MAX_UPLOAD_RECORDS} records"
                recs = recs[:MAX_UPLOAD_RECORDS]
            b.records[key] = recs
        except (json.JSONDecodeError, ValueError, csv.Error) as exc:
            b.errors[key] = f"parse error: {exc}"
    return b


def load_bundle_from_dir(path: Path, *, origin: str = "local_simulated") -> EvidenceBundle:
    texts: dict[str, str] = {}
    for fname in FILES:
        f = path / fname
        if f.exists():
            texts[fname] = f.read_text(encoding="utf-8")
    return bundle_from_texts(texts, origin=origin, label=path.name)
