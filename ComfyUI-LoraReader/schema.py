"""Versioned, dependency-free workflow and execution data."""

import json
import os
import re
import uuid
from datetime import UTC, datetime

SCHEMA_VERSION = 1


def relative(name):
    if (
        not isinstance(name, str)
        or not name
        or ":" in name
        or "\0" in name
        or ("\\" in name and os.sep != "\\")
        or any(p in ("", ".", "..") for p in re.split(r"[/\\]", name))
    ):
        raise ValueError("Invalid registered LoRA name")
    return name


def words(value):
    if isinstance(value, list):
        return [v.strip() for v in value if isinstance(v, str) and v.strip()]
    value = "" if value is None else text(value)
    start = 0
    depth = 0
    escaped = False
    result = []
    for i, ch in enumerate(text(value)):
        if escaped:
            escaped = False
        elif ch == "\\":
            escaped = True
        elif ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif not depth and ch in ",，\n":
            result.append(value[start:i].strip())
            start = i + 1
    return [w for w in result + [value[start:].strip()] if w]


def text(value):
    if not isinstance(value, str):
        raise TypeError("Expected text")
    return value


def join(*parts):
    return ", ".join(p for p in parts if text(p).strip())


def encode(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def parse_snapshot(raw):
    doc = json.loads(raw)
    if (
        not isinstance(doc, dict)
        or type(doc.get("schema_version")) is not int
        or doc["schema_version"] != SCHEMA_VERSION
        or doc.get("engine") not in ("native", "naiba_visual")
    ):
        raise ValueError(
            "Unsupported LoraReader version or engine · 请切换引擎或返回原节点"
        )
    if not isinstance(doc.get("rows"), list):
        raise TypeError("Expected ordered rows")
    for i, row in enumerate(doc["rows"], 1):
        if (
            not isinstance(row, dict)
            or not {"name", "row_id", "enabled", "strength_model", "strength_clip"}
            <= row.keys()
        ):
            raise ValueError(f"Invalid row #{i}")
        if row.get("reader_rel_path") is not None:
            relative(row["reader_rel_path"])
    return doc


def make_take(
    doc,
    records,
    sources,
    node_id,
    prompt,
    extra,
    model,
    clip,
    scene,
    negative_in,
    positive,
    negative,
):
    try:
        from comfyui_version import __version__ as version
    except ImportError:
        version = None
    workflow_id = ((extra or {}).get("workflow") or {}).get("id")
    inputs = (prompt or {}).get(str(node_id), {}).get("inputs", {})
    applied = []
    for row, r in zip(doc["rows"], records, strict=True):
        if r["loaded"]:
            applied.append(
                {
                    "row_id": r["row_id"],
                    "name": r["name"],
                    "reader_rel_path": row.get("reader_rel_path"),
                    "sha256": r["sha256"],
                    "role": row.get("role", "unclassified"),
                    "configured_m": r["strength_model"],
                    "configured_c": r["strength_clip"],
                    "effective_m": r["effective_model"],
                    "effective_c": r["effective_clip"],
                    "emits_words": r["emits_words"],
                    "costume_source": r["costume_source"],
                    "schedule_active": r.get("schedule_active", False),
                }
            )
    return {
        "take_version": 1,
        "take_id": str(uuid.uuid4()),
        "created_at": datetime.now(UTC).isoformat(),
        "workflow_id": workflow_id,
        "node_id": node_id,
        "engine": "native",
        "engine_version": version,
        "compare_group_id": doc.get("compare_group_id"),
        "candidate_id": doc.get("candidate_id"),
        "snapshot": doc,
        "effective_ports": {
            "model": model is not None,
            "clip": clip is not None,
            "scene_in": "scene_in" in inputs or bool(scene),
            "negative_in": "negative_in" in inputs or bool(negative_in),
        },
        "applied_rows": applied,
        "word_sources": sources,
        "resolved_positive": positive,
        "resolved_negative": negative,
        "resolved_trigger_words": ", ".join(sources),
        "external_scene_in": scene,
        "external_negative_in": negative_in,
        "warnings": [
            f"{r['name']}: {warning}" for r in records for warning in r["warnings"]
        ],
        "incomplete_fields": [
            name
            for name, value in (
                ("workflow_id", workflow_id),
                ("engine_version", version),
                ("node_id", node_id),
                ("sampling", None),
            )
            if value is None
        ],
    }
