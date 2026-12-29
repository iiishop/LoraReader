"""Preview on a copy. Only exact, reviewed name + digest pairs can change bindings."""

import re
from copy import deepcopy

from .identity import legacy, relative


def check_fields(value):
    if isinstance(value, list):
        for entry in value:
            check_fields(entry)
    elif isinstance(value, dict):
        for key, entry in value.items():
            if key.lower() in {
                "api_key",
                "apikey",
                "password",
                "token",
                "authorization",
                "cookie",
                "headers",
                "url",
                "image_url",
                "base_url",
                "access_token",
                "session",
                "absolute_path",
                "lora_path",
            }:
                raise ValueError("配方含连接信息或私有字段")
            check_fields(entry)


def validate(snapshot):
    check_fields(snapshot)
    if not isinstance(snapshot, dict) or not isinstance(snapshot.get("rows"), list):
        raise TypeError("需要完整配方")
    ids = set()
    for row in snapshot["rows"]:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("row_id"), str)
            or not row["row_id"]
            or row["row_id"] in ids
        ):
            raise ValueError("行标识缺失或重复")
        ids.add(row["row_id"])
        relative(row["name"])
        if row.get("reader_rel_path") is not None:
            relative(row["reader_rel_path"])
        if type(row.get("enabled", True)) is not bool:
            raise ValueError("无效启用状态")
        sha = row.get("sha256")
        if sha is not None and (
            not isinstance(sha, str) or not re.fullmatch("[a-fA-F0-9]{64}", sha)
        ):
            raise ValueError("无效文件摘要")


def verify(
    snapshot,
    registry,
    *,
    choices=None,
    propose=None,
    force=False,
    locate=False,
    old_format=False,
    reader_bound=False,
    unavailable=frozenset(),
):
    draft = deepcopy(snapshot)
    if type(draft.get("schema_version")) is not int or draft["schema_version"] != 1:
        return {"ready": False, "items": [], "warning": "未知版本，仅可导出原件"}
    if old_format:
        for row in draft["rows"]:
            row["name"] = legacy(row["name"], registry.files)
    validate(draft)
    choices = choices or {}
    hashes = {}

    def candidate(name):
        if name not in hashes:
            hashes[name] = registry.sha(name, force)
        return {"name": name, "sha256": hashes[name]}

    items = []
    seen = set()
    ready = True
    for row in draft["rows"]:
        rid, name = row["row_id"], row["name"]
        expected = (row.get("sha256") or "").lower()
        if expected:
            row["sha256"] = expected
        enabled = row.get("enabled", True)
        options = []
        status = "missing"
        if name in registry.files and rid not in unavailable:
            actual = candidate(name)
            options = [actual]
            status = (
                "verified"
                if expected == actual["sha256"]
                else ("changed" if expected else "first")
            )
        else:
            if locate and expected:
                options = [
                    candidate(n)
                    for n in registry.files
                    if candidate(n)["sha256"] == expected
                ]
                if options:
                    status = "relocated" if len(options) == 1 else "ambiguous"
            if not options and enabled:
                options = [
                    candidate(n)
                    for n in registry.files
                    if n.split("/")[-1] == name.split("/")[-1]
                ]
                if options:
                    status = "same_name"
        if propose and rid in propose:
            proposed = relative(propose[rid])
            options = [candidate(proposed)]
            status = "proposed"
        if rid in choices:
            choice = choices[rid]
            if choice.get("name") not in registry.files or choice != candidate(
                choice["name"]
            ):
                raise ValueError("候选已变化，请重新复核")
            if (
                rid in unavailable
                or choice["name"] != name
                or (expected != choice["sha256"] and (expected or not reader_bound))
            ):
                row["reader_rel_path"] = None
            row.update(choice)
            options = [choice]
            status = "verified"
        if enabled:
            if status == "verified":
                sha = row["sha256"].lower()
                if sha in seen:
                    status = "duplicate"
                seen.add(sha)
            ready &= status == "verified"
        items.append(
            {
                "row_id": rid,
                "execution_name": registry.execution_name(row["name"]),
                "name": row["name"],
                "enabled": enabled,
                "status": status,
                "candidates": options,
            }
        )
    return {
        "ready": ready,
        "items": items,
        "snapshot": draft,
        "registered": sorted(registry.files)
        if any(i["status"] != "verified" for i in items)
        else [],
    }
