"""Stateless recipe transformations. The browser owns saved partial recipes."""

import json
import os
import re
import uuid

if __package__:
    from . import naiba_adapter
    from .schema import relative
else:
    import naiba_adapter
    from schema import relative

REQUIRED = {"name", "enabled", "strength_model", "strength_clip"}
FIELDS = REQUIRED | {"sha256", "strength_schedule"}
WORDS = {"trigger_words", "extra_triggers", "trigger_mode"}


def project(rows, *, partial=False, strict=False):
    fields = FIELDS | WORDS if partial else FIELDS
    if not isinstance(rows, list):
        raise TypeError("需要 Naiba 数组")
    result = []
    for r in rows:
        if (
            not isinstance(r, dict)
            or not REQUIRED <= r.keys()
            or (strict and r.keys() - fields)
        ):
            raise ValueError("仅接受已转换的兼容数组，请检查字段")
        name = relative(r["name"])
        if strict:
            name = os.path.normpath(name)
        if type(r["enabled"]) is not bool or any(
            type(x) not in (float, int) or not -100 <= x <= 100
            for x in (r["strength_model"], r["strength_clip"])
        ):
            raise ValueError("请检查开关及 M/C")
        if r.get("sha256") and not re.fullmatch("[0-9a-fA-F]{64}", r["sha256"]):
            raise ValueError("需要完整 SHA256")
        naiba_adapter.scheduled(r)
        item = {k: v for k, v in r.items() if k in fields and v is not None}
        item["name"] = name
        if not item.get("sha256"):
            item.pop("sha256", None)
        if partial:
            for k in WORDS & item.keys():
                value = item[k]
                if not isinstance(value, str) and not (
                    k != "trigger_mode"
                    and isinstance(value, list)
                    and all(isinstance(t, str) for t in value)
                ):
                    raise ValueError("触发词格式无效")
        result.append(item)
    return result


def imports(data):
    if isinstance(data, str):
        data = json.loads(data)
    if isinstance(data, list):
        return [project(data, strict=True)]
    if not isinstance(data, dict):
        raise TypeError("需要数组或 Visual 工作流")
    found = []
    for node in data.get("nodes", list(data.values())):
        if not isinstance(node, dict):
            continue
        if node.get("type") == "VisualLoRALoader":
            raw = node["widgets_values"][0]
        elif node.get("class_type") == "VisualLoRALoader":
            raw = node["inputs"]["lora_data"]
        else:
            continue
        found.append(
            project(json.loads(raw) if isinstance(raw, str) else raw, strict=True)
        )
    if not found:
        raise ValueError("工作流中没有可复制的 Visual 配置")
    return found


def selection(rows, ids):
    chosen = [r for r in rows if r["row_id"] in ids]
    if not chosen or any(r.get("role") == "character" for r in chosen):
        raise ValueError("请选择非角色行")
    return project(chosen, partial=True)


def preview(rows, items, targets, adopt):
    result = list(rows)
    changes = []
    incoming = project(items, partial=True, strict=True)
    # Reserve existing matches before taking replacement slots. A later duplicate
    # must keep its identity even if an earlier new entry needs a slot.
    names = {r["name"] for r in incoming}
    hashes = {r["sha256"].lower() for r in incoming if r.get("sha256")}
    slots = [
        i
        for i, r in enumerate(rows)
        if r["name"] not in names
        and r.get("sha256") not in hashes
        and r["row_id"] in targets
        and not r.get("locked")
        and r.get("role") != "character"
    ]
    for item in incoming:
        name = item["name"]
        if item.get("sha256"):
            item["sha256"] = item["sha256"].lower()
        duplicate = next(
            (
                i
                for i, r in enumerate(result)
                if r["name"] == name
                or (item.get("sha256") and item["sha256"] == r.get("sha256"))
            ),
            None,
        )
        if duplicate is not None:
            old = result[duplicate]
            if old.get("role") == "character":
                changes.append("角色保留 · " + name)
                continue
            if old.get("locked") or not adopt:
                changes.append(
                    ("锁定保留" if old.get("locked") else "重复跳过") + " · " + name
                )
                continue
            if old.get("sha256") and item.get("sha256", old["sha256"]) != old["sha256"]:
                raise ValueError("同名摘要不同，请先复核文件 · " + name)
            # Keep the local binding and unrelated metadata when adopting weights.
            updated = {
                **old,
                **item,
                "name": old["name"],
                "strength_schedule": item.get("strength_schedule"),
            }
            if "strength_schedule" not in old and "strength_schedule" not in item:
                updated.pop("strength_schedule")
            if (
                updated.get("linked")
                and updated["strength_model"] != updated["strength_clip"]
            ):
                updated["linked"] = False
            result[duplicate] = updated
            changes.append("采用预设 · " + name)
        elif slots:
            index = slots.pop(0)
            old = result[index]
            result[index] = dict(item, row_id=old["row_id"])
            changes.append("替换 " + old["name"] + " → " + name)
        else:
            result.append(dict(item, row_id=str(uuid.uuid4())))
            changes.append("追加 · " + name)
    return {"rows": result, "changes": changes}


def register_routes(routes):
    from server import PromptServer

    if getattr(PromptServer.instance, "app", None) is None:
        return
    from aiohttp import web

    @routes.get("/lorareader/v1/naiba/capabilities")
    async def capabilities(request):
        try:
            naiba_adapter.probe()
        except ValueError as e:
            return web.json_response({"visual": False, "reason": str(e)})
        return web.json_response({"visual": True, "version": naiba_adapter.VERSION})

    def route(path, transform):
        @routes.post("/lorareader/v1/" + path)
        async def handle(request):
            if request.content_type != "application/json":
                raise web.HTTPUnsupportedMediaType()
            try:
                data = await request.json()
                if not isinstance(data, dict):
                    raise TypeError("需要 JSON 对象")
                return web.json_response(
                    transform(data), dumps=lambda d: json.dumps(d, allow_nan=False)
                )
            except (
                ValueError,
                TypeError,
                KeyError,
                IndexError,
                RecursionError,
                AttributeError,
            ) as exc:
                return web.json_response(
                    {"error": str(exc) or "配方格式错误"}, status=400
                )

    route("naiba/import", lambda d: imports(d["source"]))
    route("naiba/export", lambda d: project(d["rows"]))
    route("partial-recipes", lambda d: selection(d["rows"], d["ids"]))
    route(
        "partial-recipes/preview-apply",
        lambda d: preview(d["rows"], d["items"], d["targets"], d["adopt"]),
    )
