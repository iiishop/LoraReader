"""Only call Naiba through a registered Visual node. Never load it on import."""

import hashlib
import inspect
import json
import os
import posixpath
import re
from pathlib import Path

if __package__:
    from . import identity
else:
    import identity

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


CONSTANT_STACKS = {"ListLoRALoader", "MultiLoraLoader", "MultiLoraLoaderOnlyModel"}
NAIBA = CONSTANT_STACKS | {"VisualLoRALoader"}
CONFIG_PORTS = {
    "MultiLoraLoader": "lora_data",
    "MultiLoraLoaderOnlyModel": "lora_data",
    "ListLoRALoader": "lora_list",
    "VisualLoRALoader": "lora_data",
    "LoraReaderLoader": "snapshot",
    "LoraLoader": "lora_name",
    "LoraLoaderModelOnly": "lora_name",
}


def static_rows(prompt, kind, inputs):
    """Trace known constant sources without evaluating any other node."""
    if kind in ("LoraLoader", "LoraLoaderModelOnly"):
        weights = (
            ("strength_model",)
            if kind == "LoraLoaderModelOnly"
            else ("strength_model", "strength_clip")
        )
        if all(inputs.get(k) == 0 for k in weights):
            return []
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
        if slot == 0 and source_kind == "Reroute" and len(ports) == 1:
            raw = next(iter(ports.values()))
        elif slot == 0 and source_kind in (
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


def canonical(name):
    # Comfy resolves relative paths against a virtual root before looking in each folder.
    return posixpath.normpath("/" + name.replace("\\", "/")).lstrip("/")


def resolve_file(name, kind):
    if not name:
        return None
    try:
        import folder_paths
    except ModuleNotFoundError:
        return None
    portable = name.replace("\\", "/").lstrip("/")
    candidates = (portable, name) if kind in NAIBA else (name, portable)
    for candidate in dict.fromkeys((*candidates, canonical(name))):
        if not candidate:
            continue
        found = folder_paths.get_full_path("loras", candidate)
        if found and Path(found).is_file():
            real = Path(found).resolve(strict=True)
            stat = real.stat()
            return real, stat
    return None


def valid_sha(row):
    sha = row.get("sha256")
    return (
        sha.lower()
        if isinstance(sha, str) and re.fullmatch("[a-fA-F0-9]{64}", sha)
        else None
    )


class ActiveFiles:
    """Use verified local records. Only hash peers that could be byte copies."""

    def __init__(self, rows):
        self.names = set()
        self.hashes = set()
        self.paths = set()
        self.files = set()
        self.sizes = set()
        for row in rows:
            name = row["name"]
            if key := canonical(name):
                self.names.add(key)
            if sha := valid_sha(row):
                self.hashes.add(sha)
            if resolved := resolve_file(name, "LoraReaderLoader"):
                path, stat = resolved
                self.paths.add(os.path.normcase(str(path)))
                if stat.st_ino:
                    self.files.add((stat.st_dev, stat.st_ino))
                self.sizes.add(stat.st_size)
                if not sha:
                    self.hashes.add(identity.digest(path))

    def matches(self, row, kind):
        if valid_sha(row) in self.hashes:
            return True
        name = row.get("name") or ""
        if not isinstance(name, str):
            raise TypeError("无法核对串联文件名，请从原底模并联")
        resolved = resolve_file(name, kind)
        if not resolved or not self.paths:
            return canonical(name) in self.names
        path, stat = resolved
        if (stat.st_dev, stat.st_ino) in self.files or os.path.normcase(
            str(path)
        ) in self.paths:
            return True
        if stat.st_size not in self.sizes:
            return False
        if not any(path.is_relative_to(root) for root in self.roots()):
            raise ValueError("串联文件越出注册目录，请从原底模并联")
        return identity.digest(path) in self.hashes

    @staticmethod
    def roots():
        import folder_paths

        return (Path(root).resolve() for root in folder_paths.get_folder_paths("loras"))


def sources(prompt, *links, weights=False):
    """Follow data edges, keeping configuration branches out of the weight chain."""
    stack = list(links)
    seen = set()
    while stack:
        wire = stack.pop()
        if not isinstance(wire, list) or len(wire) != 2 or type(wire[1]) is not int:
            continue
        key, slot = str(wire[0]), wire[1]
        if (key, slot) in seen:
            continue
        seen.add((key, slot))
        node = prompt.get(key, {})
        inputs = node.get("inputs", {})
        kind = node.get("class_type")
        if kind in CONFIG_PORTS:
            if weights:
                if slot not in (0, 1):
                    continue
                stack.extend(inputs.get(k) for k in ("model", "clip"))
            else:
                stack.append(inputs.get(CONFIG_PORTS[kind]))
        else:
            stack.extend(inputs.values())
    return seen


def weight_sources(prompt, inputs):
    return sources(prompt, inputs.get("model"), inputs.get("clip"), weights=True)


def guard_graph(prompt, node_id, curved, rows=()):
    if not prompt or node_id is None:
        return
    current = str(node_id)
    active = [r for r in rows if r.get("loaded", r.get("enabled"))]
    upstream = weight_sources(prompt, prompt.get(current, {}).get("inputs", {}))
    files = None
    for key, node in prompt.items():
        kind = node.get("class_type")
        if kind not in CONFIG_PORTS or str(key) == current:
            continue
        inputs = node["inputs"]
        wired = (current, 3) in sources(prompt, inputs.get(CONFIG_PORTS[kind]))
        if wired and curved and kind in CONSTANT_STACKS:
            raise ValueError(f"{kind} 不支持曲线，请返回 VisualLoRALoader")
        downstream = weight_sources(prompt, inputs)
        if not any(
            (current, slot) in downstream or (str(key), slot) in upstream
            for slot in (0, 1)
        ):
            continue
        if wired:
            raise ValueError("请从原底模并联，禁止串联重复加载")
        if not active:
            continue
        if files is None:
            files = ActiveFiles(active)
        for row in static_rows(prompt, kind, inputs):
            if (
                isinstance(row, dict)
                and row.get("enabled", True)
                and files.matches(row, kind)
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
