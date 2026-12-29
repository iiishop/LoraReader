"""Only call Naiba through a registered Visual node. Never load it on import."""

import hashlib
import inspect
import json
from pathlib import Path

VERSION = "010c8c5176ef8da3e506ac398d56d9bba2e2efe5"
# Upstream has no versioned capabilities API. Check the tested sources (also CRLF).
SOURCES = {
    "visual_lora_loader.py": "2618549e14f603a3995d7844c7cfd87e69d23042ab0ba82e3f785722ff4e68c4",
    "lora_schedule_utils.py": "7d152514acfb0f79dc35cdf7517c6d6a06f4b46ab046ee9fe1986dcde6f79c65",
    "lora_curve_dynamic.py": "9cf00db9fee095ace66103522eada5b2786f9aec1a53b5d2bdb83b2aa612d6c4",
}


def probe():
    import nodes

    try:
        cls = getattr(nodes, "NODE_CLASS_MAPPINGS", {}).get("VisualLoRALoader")
        if not inspect.isclass(cls) or cls.FUNCTION != "load_loras":
            raise ValueError("未安装或入口不兼容")
        inputs = cls.INPUT_TYPES()
        if (
            inputs["required"]["lora_data"][0] != "STRING"
            or inputs["optional"]["model"][0] != "MODEL"
            or inputs["optional"]["clip"][0] != "CLIP"
            or tuple(cls.RETURN_TYPES) != ("MODEL", "CLIP", *("STRING",) * 4)
            or tuple(cls.RETURN_NAMES)
            != (
                "model",
                "clip",
                "lora_names",
                "preset_json",
                "lora_info",
                "trigger_words",
            )
        ):
            raise ValueError("端口不兼容")
        method = cls().load_loras
        inspect.signature(method).bind(model=None, clip=None, lora_data="[]")
        path = Path(inspect.getfile(cls))
        if path.name != "visual_lora_loader.py" or any(
            hashlib.sha256(
                (path.parent / name).read_bytes().replace(b"\r\n", b"\n")
            ).hexdigest()
            != expected
            for name, expected in SOURCES.items()
        ):
            raise ValueError("版本不兼容")
        return method
    except Exception as exc:
        raise ValueError(
            "VisualLoRALoader 未安装或不兼容，请使用 Naiba 010c8c5、切换常量副本或返回原节点"
        ) from exc


def scheduled(row):
    s = row.get("strength_schedule")
    if s is None:
        return False
    if (
        not isinstance(s, dict)
        or type(s.get("enabled")) is not bool
        or type(s.get("points", 20)) is not int
        or any(
            type(s.get(k, 0)) not in (int, float)
            for k in ("start_strength", "end_strength")
        )
        or not isinstance(s.get("strength_list", ""), (str, type(None)))
        or s.keys()
        - {
            "enabled",
            "curve",
            "points",
            "strength_list",
            "start_strength",
            "end_strength",
        }
        or s.get("curve", "linear")
        not in ("linear", "ease_in", "ease_out", "ease_in_out", "cosine")
    ):
        raise ValueError("未知 strength_schedule 字段或类型，请返回原节点")
    return row["enabled"] and s["enabled"]


CONFIG_PORTS = {
    "ListLoRALoader": "lora_list",
    "VisualLoRALoader": "lora_data",
    "LoraReaderLoader": "snapshot",
    "LoraLoader": "lora_name",
    "LoraLoaderModelOnly": "lora_name",
}


def static_rows(prompt, kind, inputs):
    """Trace known constant sources without evaluating any other node."""
    raw = inputs.get(CONFIG_PORTS[kind])
    seen = set()
    while isinstance(raw, list) and len(raw) == 2:
        key, slot = str(raw[0]), raw[1]
        if key in seen:
            break
        seen.add(key)
        source = prompt.get(key, {})
        source_kind = source.get("class_type")
        ports = source.get("inputs", {})
        if slot == 0 and source_kind in (
            "PrimitiveString",
            "PrimitiveStringMultiline",
            "Reroute",
        ):
            raw = ports.get("value")
        elif slot == 3 and source_kind in ("LoraReaderLoader", "VisualLoRALoader"):
            # Both expose their configured stack as preset_json on port 3.
            kind = source_kind
            raw = ports.get(CONFIG_PORTS[kind])
        else:
            break
    if not isinstance(raw, str):
        raise TypeError("无法核对串联加载器的动态输入，请从原底模并联")
    if kind in ("LoraLoader", "LoraLoaderModelOnly"):
        return [{"name": raw}]
    try:
        value = json.loads(raw)
    except ValueError:
        return []
    if kind == "LoraReaderLoader" and isinstance(value, dict):
        value = value.get("rows")
    return value if isinstance(value, list) else []


def comparison_name(name):
    # Match Naiba's portable path spelling without changing the execution key.
    return str(name).replace("\\", "/").lstrip("/")


def guard_graph(prompt, node_id, curved, rows=()):
    if not prompt or node_id is None:
        return

    def depends(link, slots):
        stack = [link]
        seen = set()
        while stack:
            wire = stack.pop()
            if not isinstance(wire, list) or len(wire) != 2 or type(wire[1]) is not int:
                continue
            key = str(wire[0])
            if key == str(node_id):
                if wire[1] in slots:
                    return True
                continue
            if key not in seen:
                seen.add(key)
                stack.extend(prompt.get(key, {}).get("inputs", {}).values())
        return False

    names = {comparison_name(r["name"]) for r in rows if r["enabled"]}
    hashes = {r["sha256"] for r in rows if r["enabled"] and r.get("sha256")}
    for node in prompt.values():
        kind = node.get("class_type")
        if kind not in CONFIG_PORTS:
            continue
        inputs = node["inputs"]
        preset = inputs.get(CONFIG_PORTS[kind])
        wired = depends(preset, {3})
        if wired and curved and kind == "ListLoRALoader":
            raise ValueError("ListLoRALoader 不支持曲线，请返回 VisualLoRALoader")
        if not any(depends(inputs.get(k), {0, 1}) for k in ("model", "clip")):
            continue
        if not wired and not names:
            continue
        if wired or any(
            isinstance(r, dict)
            and r.get("enabled", True)
            and (
                comparison_name(r.get("name")) in names
                or str(r.get("sha256")).lower() in hashes
            )
            for r in static_rows(prompt, kind, inputs)
        ):
            raise ValueError("请从原底模并联，禁止串联重复加载")


def delegate(preset, model, clip, applied):
    method = probe()
    if not applied:
        return model, clip
    result = method(
        model=model, clip=clip, lora_data=json.dumps(preset, allow_nan=False)
    )
    if len(result) != 6 or json.loads(result[2]) != [
        name.replace("\\", "/") for name in applied
    ]:
        raise ValueError("VisualLoRALoader 加载清单不符，请返回原节点")
    return result[:2]
