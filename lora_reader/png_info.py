"""A1111 parameters and ComfyUI API / workflow graphs."""

import json
import math
import re

from PIL import Image


def decode(value):
    if isinstance(value, bytes):
        if value.startswith(b"UNICODE\0"):
            value = value[8:]
            return value.decode(
                "utf-16-be" if value[:1] == b"\0" else "utf-16-le", errors="replace"
            ).strip("\0\ufeff")
        return (
            value.removeprefix(b"ASCII\0\0\0")
            .decode("utf8", errors="replace")
            .strip("\0")
        )
    return str(value)


def workflow_graph(flow):
    links = {
        link[0]: [str(link[1]), link[2]]
        for link in flow.get("links", [])
        if isinstance(link, list) and len(link) >= 3
    }
    graph = {}
    for node in flow.get("nodes", []):
        kind = node["type"]
        keys = {
            "CLIPTextEncode": ["text"],
            "CheckpointLoaderSimple": ["ckpt_name"],
            "KSampler": [
                "seed",
                "control",
                "steps",
                "cfg",
                "sampler_name",
                "scheduler",
                "denoise",
            ],
        }.get(kind, [])
        inputs = dict(zip(keys, node.get("widgets_values") or []))
        inputs.update(
            {
                i["name"]: links[i["link"]]
                for i in node.get("inputs", [])
                if i.get("link") in links
            }
        )
        graph[str(node["id"])] = {"class_type": kind, "inputs": inputs}
    return graph


def comfy(graph):
    def upstream(link, field, seen):
        if not isinstance(link, list) or not link or str(link[0]) in seen:
            return ""
        key = str(link[0])
        seen.add(key)
        values = graph.get(key, {}).get("inputs", {})
        if field in values and isinstance(values[field], str):
            return values[field]
        for child in values.values():
            value = upstream(child, field, seen)
            if value:
                return value
        return ""

    for node in graph.values():
        if node.get("class_type") in ("KSampler", "KSamplerAdvanced"):
            values = node["inputs"]
            return {
                "positive": upstream(values.get("positive"), "text", set()),
                "negative": upstream(values.get("negative"), "text", set()),
                "sampler": values.get("sampler_name"),
                "steps": values.get("steps"),
                "cfg": values.get("cfg"),
                "seed": values.get("seed", values.get("noise_seed")),
                "model": upstream(values.get("model"), "ckpt_name", set()),
            }
    return {}


def _weight(value):
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (ValueError, TypeError, OverflowError):
        return None
    return number if math.isfinite(number) else None


def _name(value):
    if not isinstance(value, str):
        return ""
    base = value.replace("\\", "/").rsplit("/", 1)[-1].strip()
    base = re.sub(r"\.(?:safetensors|pt|ckpt)$", "", base, flags=re.IGNORECASE).strip()
    return "" if base.casefold() in ("none", ".", "..") else base


def _entry(name, model=None, clip=None, source="comfyui"):
    return {
        "name": name,
        "weight": _weight(model),
        "clip_weight": _weight(clip),
        "hash": None,
        "source": source,
    }


def _a1111_loras(raw):
    found = {}
    for tag in re.finditer(
        r"<lora:((?:[a-z]:[/\\])?[^:<>\r\n]+):([^:<>\r\n]*)(?::([^:<>\r\n]*))?>",
        raw,
        re.IGNORECASE,
    ):
        path, model, clip = tag.groups()
        if name := _name(path):
            found.setdefault(name.casefold(), _entry(name, model, clip, "a1111_prompt"))
    for hashes in re.finditer(
        r'(?:^|,)\s*Lora hashes:\s*"([^"\r\n]*)"', raw, re.IGNORECASE | re.MULTILINE
    ):
        for pair in hashes[1].split(","):
            path, _, digest = pair.rpartition(":")
            name = _name(path)
            if name and digest.strip():
                item = found.setdefault(
                    name.casefold(), _entry(name, source="a1111_hashes")
                )
                item["hash"] = digest.strip()
    return list(found.values())


def _off(value):
    return str(value).strip().lower() in ("off", "false", "0", "disabled")


def _slots(inputs):
    slots = []
    for key in inputs:
        match = re.fullmatch(r"lora_name(?:_([0-9]+))?", key)
        if match:
            slots.append(match[1] or "")
    count = _weight(inputs.get("lora_count"))
    mode = str(inputs.get("input_mode")).lower()
    for index in sorted(slots, key=lambda i: (len(i), i)):
        if index and count is not None and float(index) > count:
            continue
        suffix = "_" + index if index else ""
        if any(_off(inputs.get(key + suffix)) for key in ("switch", "enabled", "on")):
            continue
        name = _name(inputs["lora_name" + suffix])
        if not name:
            continue
        model_keys = (
            ("strength_model", "model_str", "lora_wt")
            if mode == "advanced"
            else ("strength_model", "lora_wt", "model_str")
        )
        model = next(
            (inputs[k + suffix] for k in model_keys if k + suffix in inputs), None
        )
        clip = inputs.get("strength_clip" + suffix, inputs.get("clip_str" + suffix))
        if mode == "simple" and "lora_wt" + suffix in inputs:
            clip = None
        yield _entry(name, model, clip)


def _positional(kind, widgets):
    # UI exports without input names need the corresponding widget layout.
    if kind in ("LoraLoader", "LoraLoaderModelOnly"):
        keys = ["lora_name", "strength_model", "strength_clip"]
        return dict(zip(keys[:2] if kind.endswith("ModelOnly") else keys, widgets))
    fields = {}
    if kind == "CR LoRA Stack":
        keys = ("switch", "lora_name", "model_str", "clip_str")
    elif kind == "LoRA Stacker" and len(widgets) >= 2:
        mode, count = widgets[0], _weight(widgets[1])
        fields.update(input_mode=mode, lora_count=count)
        widgets = widgets[2:]
        keys = ("lora_name", "lora_wt", "model_str", "clip_str")
        if count and len(widgets) == count * 2:
            keys = keys[:2]
        elif count and len(widgets) == count * 3:
            keys = ("lora_name", "model_str", "clip_str")
    else:
        return fields
    for i, value in enumerate(widgets):
        slot, column = divmod(i, len(keys))
        fields[f"{keys[column]}_{slot + 1}"] = value
    return fields


def _fields(node):
    inputs = node.get("inputs")
    fields = dict(inputs) if isinstance(inputs, dict) else {}
    widgets = node.get("widgets_values")
    if isinstance(widgets, dict):
        fields.update(widgets)
    elif isinstance(widgets, list):
        fields.update(_positional(node.get("type"), widgets))
        if isinstance(inputs, list):
            names = [
                i["name"]
                for i in inputs
                if isinstance(i, dict)
                and isinstance(i.get("name"), str)
                and "widget" in i
            ]
            fields.update(zip(names, widgets))
    return fields


def _disabled(node, fields):
    return (
        _off(node.get("enabled"))
        or _off(fields.get("enabled"))
        or _off(fields.get("on"))
    )


def _prompt_edges(nodes):
    for dst, node in nodes.items():
        inputs = node.get("inputs")
        if not isinstance(inputs, dict):
            continue
        for value in inputs.values():
            if (
                isinstance(value, list)
                and len(value) == 2
                and type(value[0]) in (str, int)
                and type(value[1]) is int
            ):
                yield str(value[0]), dst


def _workflow_edges(nodes, links):
    # A port list, even an empty one, supersedes stale link table entries.
    origins = {}
    for link in links:
        if not isinstance(link, list) or len(link) < 3:
            continue
        key, src = link[:2]
        if type(key) not in (int, str) or type(src) not in (int, str):
            continue
        origins[str(key)] = str(src)
        if len(link) >= 4 and type(link[3]) in (int, str):
            dst = str(link[3])
            if dst in nodes and not isinstance(nodes[dst].get("inputs"), list):
                yield str(src), dst

    for dst, node in nodes.items():
        ports = node.get("inputs")
        if not isinstance(ports, list):
            continue
        for port in ports:
            if isinstance(port, dict) and type(port.get("link")) in (int, str):
                key = str(port["link"])
                if key in origins:
                    yield origins[key], dst


def _sink_tier(node):
    fields = _fields(node)
    if node.get("mode") in (2, 4) or _disabled(node, fields):
        return None
    kind = str(node.get("class_type", node.get("type", "")))
    inputs = node.get("inputs")
    keys = set(fields)
    if isinstance(inputs, list):
        keys.update(str(port.get("name")) for port in inputs if isinstance(port, dict))
    widgets = node.get("widgets_values")
    values = widgets if isinstance(widgets, list) else fields.values()
    payload = any(k == "lora_name" or k.startswith("lora_name_") for k in keys) or any(
        isinstance(v, dict) and "lora" in v and "strength" in v
        for v in [fields, *values]
    )
    words = {
        w.lower()
        for w in re.findall(r"[A-Z]+(?=[A-Z][a-z]|[^a-zA-Z]|$)|[A-Z]?[a-z]+", kind)
    }
    if not payload:
        if (
            words & {"save", "saver", "export", "websocket"}
            or {"web", "socket"} <= words
            or keys & {"filename_prefix", "save_output"}
        ):
            return 0
        if "preview" in words:
            return 1
    if words & {
        "decode",
        "sampler",
        "ksampler",
        "detailer",
        "upscale",
        "guider",
    } or keys & {
        "samples",
        "latent_image",
        "sampler_name",
        "denoise",
        "sigmas",
        "guider",
    }:
        return 2
    if not payload and kind not in ("Reroute", "Note", "MarkdownNote", "PrimitiveNode"):
        return 3
    return None


def _generation_nodes(graph, *, workflow=False):
    if workflow:
        nodes = {
            (str(node["id"]) if type(node.get("id")) in (int, str) else object()): node
            for node in graph.get("nodes", [])
            if isinstance(node, dict)
        }
        edges = _workflow_edges(nodes, graph.get("links") or [])
    else:
        nodes = {str(k): v for k, v in graph.items() if isinstance(v, dict)}
        edges = _prompt_edges(nodes)

    parents = {}
    sources = set()
    for src, dst in edges:
        if src in nodes and dst in nodes:
            parents.setdefault(dst, set()).add(src)
            sources.add(src)

    tiers = [[], [], [], []]
    for dst in parents.keys() - sources:
        tier = _sink_tier(nodes[dst])
        if tier is not None:
            tiers[tier].append(dst)
    pending = next((group for group in tiers if group), None)
    if not pending:
        # Compact exports and pure cycles have no usable terminal evidence.
        return nodes.values()

    visited = set()
    while pending:
        key = pending.pop()
        if key in visited:
            continue
        visited.add(key)
        # Bypass passes inputs through. Muted stops the entire path.
        if nodes[key].get("mode") != 2:
            pending.extend(parents.get(key, ()))
    return (node for key, node in nodes.items() if key in visited)


def _comfy_loras(nodes):
    for node in nodes:
        if node.get("mode") in (2, 4):
            continue
        fields = _fields(node)
        if _disabled(node, fields):
            continue
        widgets = node.get("widgets_values")
        yield from _slots(fields)
        values = widgets if isinstance(widgets, list) else fields.values()
        for value in [fields, *values]:
            if (
                isinstance(value, dict)
                and "strength" in value
                and not _off(value.get("on"))
            ) and (name := _name(value.get("lora"))):
                yield _entry(name, value["strength"], value.get("strengthTwo"))


def info(path):
    with Image.open(path) as im:
        fields = {
            k: decode(v)
            for k, v in im.info.items()
            if k in ("parameters", "prompt", "workflow")
        }
        comment = im.getexif().get_ifd(34665).get(37510) or im.getexif().get(37510)
        if comment:
            fields.setdefault("parameters", decode(comment))
    raw = fields.get("parameters", "")
    result = {
        "positive": "",
        "negative": "",
        "sampler": None,
        "steps": None,
        "cfg": None,
        "seed": None,
        "model": None,
        "raw": raw,
        "blocks": fields,
        "loras": [],
    }
    if raw.startswith(("Prompt:", "Workflow:")):
        key, _, value = raw.partition(":")
        fields[key.lower()] = value.strip()
    elif raw:
        prompts, _, params = raw.replace("\r\n", "\n").rpartition("\nSteps:")
        positive, _, negative = (prompts or raw).partition("Negative prompt:")
        result.update(positive=positive.strip(), negative=negative.strip())
        for k, v in re.findall(
            r"(?:^|,\s*)(Steps|Sampler|CFG scale|Seed|Model):\s*([^,\n]+)",
            "Steps:" + params if prompts else "",
        ):
            cast = {"Steps": int, "Seed": int, "CFG scale": float}.get(k, str)
            try:
                result["cfg" if k == "CFG scale" else k.lower()] = cast(v.strip())
            except ValueError:
                pass
        result["loras"] = _a1111_loras(raw)
        return result
    # An execution graph can authoritatively report zero LoRAs even when
    # its sampler is unknown and other parameters need the UI workflow.
    loras_resolved = False
    for key in ("prompt", "workflow"):
        if key not in fields:
            continue
        result["raw"] = fields[key]
        try:
            graph = json.loads(fields[key])
            if key == "prompt":
                if not any(
                    isinstance(node, dict) and isinstance(node.get("inputs"), dict)
                    for node in graph.values()
                ):
                    continue
                result["loras"] = list(_comfy_loras(_generation_nodes(graph)))
                loras_resolved = True
            else:
                if not loras_resolved:
                    result["loras"] = list(
                        _comfy_loras(_generation_nodes(graph, workflow=True))
                    )
                graph = workflow_graph(graph)
            if values := comfy(graph):
                result.update(values)
                break
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
    return result
