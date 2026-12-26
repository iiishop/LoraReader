"""A1111 parameters and ComfyUI API / workflow graphs."""

import json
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
        return result
    for key in ("prompt", "workflow"):
        if key not in fields:
            continue
        result["raw"] = fields[key]
        try:
            graph = json.loads(fields[key])
            values = comfy(workflow_graph(graph) if key == "workflow" else graph)
            if values:
                result.update(values)
                break
        except (ValueError, KeyError, TypeError, AttributeError, RecursionError):
            continue
    return result
