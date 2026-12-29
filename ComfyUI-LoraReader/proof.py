"""ComfyUI output node and local, read-only PNG inspection."""

import asyncio
import io
import json
import math
import re
import sqlite3
import uuid
from datetime import UTC, datetime
from pathlib import Path

from PIL import Image
from PIL.PngImagePlugin import PngInfo

if __package__:
    from . import proof_store as store
else:
    import proof_store as store

resolve_proof = store.resolve_proof

# Only selected, typed data crosses into the portable namespace. Comfy's
# own prompt/workflow chunks are deliberately independent of this projection.
PRIVATE = re.compile(
    r"(?i)(?:[a-z]:[\\/]|(?<!\w)(?:/|\\\\|\\(?=\w))|://|localhost|\b(?:\d{1,3}\.){3}\d{1,3}\b|bearer\s|(?:token|password|api[_-]?key)\s*[:=]|\b(?:sk-|ghp_|github_pat_))"
)
TAKE = "take_version take_id created_at workflow_id node_id engine engine_version compare_group_id candidate_id"
OUTPUT = "schema_version proof_id saved_at output_node_id batch_index scope ckpt_name ckpt_sha256"
SNAP = "schema_version snapshot_id engine words_only preserve_original_prompt"
ROW = "row_id name sha256 reader_rel_path role enabled locked strength_model strength_clip linked trigger_mode trigger_source"
ACTUAL = "row_id name sha256 reader_rel_path role configured_m configured_c effective_m effective_c schedule_active"
SAMPLING = "seed steps cfg sampler_name scheduler denoise width height batch_size"
BOOL = {
    "enabled",
    "locked",
    "linked",
    "schedule_active",
    "words_only",
    "preserve_original_prompt",
    "model",
    "clip",
    "scene_in",
    "negative_in",
}
INTEGER = {
    "take_version",
    "schema_version",
    "batch_index",
    "seed",
    "steps",
    "width",
    "height",
    "batch_size",
}
NUMBER = {
    "strength_model",
    "strength_clip",
    "configured_m",
    "configured_c",
    "effective_m",
    "effective_c",
    "cfg",
    "denoise",
}
IDENTIFIER = re.compile(r"[\w.:+@-]+")
DIGEST = re.compile(r"[0-9a-fA-F]{64}")


def public(value):
    """Only for prose. Backslash-escaped punctuation is valid prompt syntax."""
    return isinstance(value, str) and not PRIVATE.search(value)


def relative_name(value, *, reader=False):
    if not isinstance(value, str):
        return False
    try:
        # Validate in wire format, but keep the exact host registration spelling.
        store.relative(value if reader else value.replace("\\", "/"))
    except ValueError:
        return False
    return True


def scalar(key, value):
    if key in ("name", "source_name", "ckpt_name", "reader_rel_path"):
        return relative_name(value, reader=key == "reader_rel_path")
    if key.endswith("sha256"):
        return isinstance(value, str) and DIGEST.fullmatch(value) is not None
    if key in BOOL:
        return type(value) is bool
    if key == "seed" and isinstance(value, str):
        return re.fullmatch(r"[0-9]+", value) is not None
    if key in INTEGER:
        return type(value) is int and value >= 0
    if key in NUMBER:
        return type(value) is int or type(value) is float and math.isfinite(value)
    if (
        key in ("node_id", "output_node_id", "candidate_id", "id")
        and type(value) is int
    ):
        return True
    return (
        isinstance(value, str)
        and IDENTIFIER.fullmatch(value) is not None
        and not re.match(
            r"(?i)(?:sk-|ghp_|github_pat_|token:|password:|api[_-]?key:)", value
        )
    )


def select(obj, keys, missing=None):
    result = {}
    for key in keys.split():
        value = obj.get(key)
        if value is None:
            continue
        if scalar(key, value):
            result[key] = value
        elif missing is not None:
            missing.add(key)
    return result


def warning(value, names):
    if not isinstance(value, str):
        return False
    prefix, sep, message = value.partition(": ")
    if not sep or not ("/" in prefix or "\\" in prefix):
        return public(value)
    return prefix in names and public(message)


def texts(obj, result, keys, missing, *, multiple=False, valid=public):
    for key in keys.split():
        value = obj.get(key)
        if value is None:
            continue
        if multiple and isinstance(value, list):
            result[key] = [part for part in value if valid(part)]
            if len(result[key]) != len(value):
                missing.add(key)
        elif valid(value):
            result[key] = value
        else:
            missing.add(key)


def project_rows(items, *, applied, missing):
    rows = []
    for item in items:
        if (
            not isinstance(item, dict)
            or not scalar("row_id", item.get("row_id"))
            or not relative_name(item.get("name"))
        ):
            missing.add("applied_rows" if applied else "snapshot_rows")
            continue
        row = select(item, ACTUAL if applied else ROW, missing)
        if applied:
            if type(item.get("emits_words")) is bool:
                row["emits_words"] = item["emits_words"]
            else:
                texts(item, row, "emits_words", missing, multiple=True)
            if not isinstance(item.get("costume_source"), dict):
                row.update(select(item, "costume_source", missing))
        else:
            texts(
                item,
                row,
                "trigger_words extra_triggers costume_words",
                missing,
                multiple=True,
            )
        for key in ("costume_source",) if applied else ("costume", "copied_costume"):
            costume = item.get(key)
            if isinstance(costume, dict):
                detail = select(
                    costume,
                    "id row_id source_row_id source_name source_sha256",
                    missing,
                )
                texts(costume, detail, "name", missing)
                texts(costume, detail, "prompt", missing, multiple=True)
                row[key] = detail
        rows.append(row)
    return rows


def project(data):
    missing = {
        k
        for k in data.get("incomplete_fields", [])
        if isinstance(k, str) and re.fullmatch(r"[a-z_][a-z0-9_]*", k)
    }
    result = select(data, TAKE + " " + OUTPUT, missing)
    texts(
        data,
        result,
        "resolved_positive resolved_negative resolved_trigger_words external_scene_in external_negative_in",
        missing,
    )
    snap = data["snapshot"]
    doc = select(snap, SNAP, missing)
    texts(snap, doc, "scene negative original_positive", missing)
    doc["rows"] = project_rows(snap["rows"], applied=False, missing=missing)
    result["snapshot"] = doc
    result["applied_rows"] = project_rows(
        data.get("applied_rows", []), applied=True, missing=missing
    )
    # Only a known row name can introduce a structured Loader warning.
    # Arbitrary prose before a colon must not gain path privileges.
    names = {r["name"] for r in doc["rows"] + result["applied_rows"]}
    texts(
        data,
        result,
        "warnings",
        missing,
        multiple=True,
        valid=lambda value: warning(value, names),
    )
    sources = {}
    for word, entries in data.get("word_sources", {}).items():
        if public(word) and isinstance(entries, list):
            sources[word] = [
                select(entry, "row_id layer", missing)
                for entry in entries
                if isinstance(entry, dict)
            ]
        else:
            missing.add("word_sources")
    result["word_sources"] = sources
    result["effective_ports"] = select(
        data.get("effective_ports", {}), "model clip scene_in negative_in", missing
    )
    result["sampling"] = select(data.get("sampling", {}), SAMPLING, missing)
    result["incomplete_fields"] = sorted(missing)
    if missing and result.get("scope") == "verified":
        result["scope"] = "partial"
    return result


def provenance(prompt, output, loader):
    """Verify actual links and output slots, never infer lineage from node count."""

    def follow(inputs, key, slot, kind):
        node_id, index = inputs[key]
        node = prompt[str(node_id)]
        if index != slot or node["class_type"] != kind:
            raise ValueError
        return str(node_id), node["inputs"]

    proof = prompt[str(output)]
    if proof["class_type"] != "LRProof":
        raise ValueError
    root = proof["inputs"]
    node, inputs = follow(root, "take", 8, "LoraReaderLoader")
    _, decode = follow(root, "images", 0, "VAEDecode")
    _, sampler = follow(decode, "samples", 0, "KSampler")
    base, checkpoint = follow(inputs, "model", 0, "CheckpointLoaderSimple")
    if (
        str(loader) != node
        or follow(inputs, "clip", 1, "CheckpointLoaderSimple")[0] != base
        or follow(decode, "vae", 2, "CheckpointLoaderSimple")[0] != base
        or follow(sampler, "model", 0, "LoraReaderLoader")[0] != node
    ):
        raise ValueError
    sampling = select(sampler, SAMPLING)
    for field, slot in (("positive", 6), ("negative", 7)):
        _, enc = follow(sampler, field, 0, "CLIPTextEncode")
        if follow(enc, "clip", 1, "LoraReaderLoader")[0] != node:
            raise ValueError
        if isinstance(enc["text"], str):
            sampling[field] = enc["text"]
        elif follow(enc, "text", slot, "LoraReaderLoader")[0] != node:
            raise ValueError
    _, latent = follow(sampler, "latent_image", 0, "EmptyLatentImage")
    if any(
        isinstance(v, list)
        for k, v in sampler.items()
        if k not in ("model", "positive", "negative", "latent_image")
    ) or any(isinstance(v, list) for v in (*latent.values(), *checkpoint.values())):
        raise ValueError
    sampling.update(select(latent, "width height batch_size"))
    return checkpoint["ckpt_name"], sampling


def checkpoint_sha(name):
    import folder_paths

    if name not in folder_paths.get_filename_list("checkpoints"):
        raise ValueError("底模未注册")
    path = Path(folder_paths.get_full_path_or_raise("checkpoints", name)).resolve()
    if not any(
        path.is_relative_to(Path(root).resolve())
        for root in folder_paths.get_folder_paths("checkpoints")
    ):
        raise ValueError("底模不在注册目录")
    return store.digest(path)


INVALID = (ValueError, TypeError, KeyError, IndexError, AttributeError)


def freeze(take, prompt, output):
    data = project(take)
    data.update(schema_version=1, scope="partial")
    missing = set(data["incomplete_fields"])
    for row in data["applied_rows"]:
        missing.update({"effective_m", "effective_c", "sha256"} - row.keys())
    data.update(select({"output_node_id": str(output)}, "output_node_id", missing))
    try:
        name, settings = provenance(prompt, output, take["node_id"])
    except INVALID:
        data["incomplete_fields"] = sorted(missing | {"image_origin"})
        return data
    for key in ("positive", "negative"):
        if key in settings:
            field = "resolved_" + key
            data.pop(field, None)
            texts({field: settings.pop(key)}, data, field, missing)
    data["sampling"] = settings
    if set(SAMPLING.split()) <= settings.keys():
        missing.discard("sampling")
    else:
        missing.add("sampling")
    data.pop("ckpt_name", None)
    data.pop("ckpt_sha256", None)
    if relative_name(name):
        data["ckpt_name"] = name
        try:
            data["ckpt_sha256"] = store.sha(checkpoint_sha(name))
        except (OSError, ValueError):
            missing.add("ckpt_sha256")
    else:
        missing.add("ckpt_name")
    data["incomplete_fields"] = sorted(missing)
    if not missing:
        data["scope"] = "verified"
    return data


def archive():
    import folder_paths

    return store.Archive(Path(folder_paths.get_system_user_directory("lorareader")))


def metadata(prompt, extra, record):
    # The host injects a non-JSON IS_CHANGED cache marker during execution.
    if prompt is not None:
        prompt = {
            key: {k: v for k, v in node.items() if k != "is_changed"}
            for key, node in prompt.items()
        }
    result = PngInfo()
    for k, v in (
        ("prompt", prompt),
        ("workflow", (extra or {}).get("workflow")),
        ("lr_atelier", record),
    ):
        if v is not None:
            result.add_text(k, json.dumps(v, allow_nan=False))
    return result


class LRProof:
    RETURN_TYPES = ("IMAGE",)
    RETURN_NAMES = ("images",)
    FUNCTION = "save_images"
    OUTPUT_NODE = True
    CATEGORY = "LoraReader"

    @classmethod
    def INPUT_TYPES(cls):
        return {
            "required": {
                "images": ("IMAGE",),
                "take": ("LR_TAKE",),
                "filename_prefix": ("STRING", {"default": "LoraReader/Proof"}),
            },
            "hidden": {
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
                "unique_id": "UNIQUE_ID",
            },
        }

    def save_images(
        self,
        images,
        take,
        filename_prefix="LoraReader/Proof",
        prompt=None,
        extra_pnginfo=None,
        unique_id=None,
    ):
        import folder_paths
        import numpy as np
        from comfy.cli_args import args

        root = Path(folder_paths.get_output_directory()).resolve()
        store.output(root, filename_prefix.replace("\\", "/") + ".png")
        _, stem, counter, sub, _ = folder_paths.get_save_image_path(
            filename_prefix, str(root), images[0].shape[1], images[0].shape[0]
        )
        disabled = args.disable_metadata
        data = freeze(take, prompt, unique_id)
        results = []
        cards = []
        for index, tensor in enumerate(images):
            record = dict(
                data,
                proof_id=str(uuid.uuid4()),
                batch_index=index,
                saved_at=datetime.now(UTC).isoformat(),
            )
            meta = None if disabled else metadata(prompt, extra_pnginfo, record)
            img = Image.fromarray(
                np.clip(255 * tensor.cpu().numpy(), 0, 255).astype(np.uint8)
            )
            while True:
                filename = (
                    f"{stem.replace('%batch_num%', str(index))}_{counter:05}_.png"
                )
                counter += 1
                name = (Path(sub) / filename).as_posix()
                path = store.output(root, name)
                try:
                    stream = path.open("xb")
                    break
                except FileExistsError:
                    continue
            with stream:
                img.save(stream, format="PNG", pnginfo=meta, compress_level=4)
            image = store.digest(path)
            results.append({"filename": filename, "subfolder": sub, "type": "output"})
            card = {
                "proof_handle": store.issue(record, path, image),
                "batch_index": index,
                "scope": record["scope"],
                "metadata": not disabled,
            }
            if not disabled:
                card.update(proof_id=record["proof_id"], image_sha256=image)
                try:
                    db = archive()
                    if db.enabled():
                        db.add(record, name, image)
                        card["archived"] = True
                except (OSError, sqlite3.Error, ValueError):
                    card["warning"] = "本机历史写入失败，请保留 PNG"
            cards.append(card)
        return {"ui": {"images": results, "proofs": cards}, "result": (images,)}


NODE_CLASS_MAPPINGS = {"LRProof": LRProof}
NODE_DISPLAY_NAME_MAPPINGS = {"LRProof": "LR Proof"}


def chunk(info, key):
    try:
        value = json.loads(info.get(key, "{}"))
        return value if isinstance(value, dict) else {}
    except (ValueError, TypeError, RecursionError):
        return {}


def valid_snapshot(doc):
    if (
        not isinstance(doc, dict)
        or doc.get("schema_version") != 1
        or doc.get("engine") not in ("native", "naiba_visual")
        or not isinstance(doc.get("rows"), list)
    ):
        return False
    for row in doc["rows"]:
        if (
            not isinstance(row, dict)
            or not isinstance(row.get("row_id"), str)
            or type(row.get("enabled")) is not bool
        ):
            return False
        store.relative(row["name"].replace("\\", "/"))
        if row.get("sha256"):
            store.sha(row["sha256"])
        if any(
            type(row.get(k)) not in (float, int) or not -100 <= row[k] <= 100
            for k in ("strength_model", "strength_clip")
        ):
            return False
    return True


# workflow_copy strips named widgets. Validate the positional values that
# LiteGraph actually loads, including KSampler's intervening seed control.
WIDGET_FIELDS = {
    "CheckpointLoaderSimple": ("ckpt_name",),
    "CLIPTextEncode": ("text",),
    "KSampler": ("seed", None, "steps", "cfg", "sampler_name", "scheduler", "denoise"),
    "EmptyLatentImage": ("width", "height", "batch_size"),
}


class WidgetConflict(ValueError):
    """The copy would use a different generation input."""


def check_widgets(node, inputs):
    values = node.get("widgets_values") or []
    named = node.get("widgets_values_named") or {}
    for index, field in enumerate(WIDGET_FIELDS.get(node["type"], ())):
        if field is None:
            continue
        if field not in inputs:
            raise WidgetConflict(field)
        actual = inputs[field]
        if isinstance(actual, list):
            # Linked text is supplied by the verified Loader connection.
            if field != "text":
                raise WidgetConflict(field)
            continue
        if (
            index >= len(values)
            or values[index] != actual
            or (field in named and named[field] != actual)
            or any(
                port["name"] == field and port.get("link") is not None
                for port in node.get("inputs", [])
            )
        ):
            raise WidgetConflict(field)


def compatible(record, prompt, workflow):
    if (
        record.get("take_version") != 1
        or record.get("scope") != "verified"
        or not record.get("proof_id")
        or not record.get("take_id")
    ):
        return False
    loader = str(record["node_id"])
    ckpt, sampling = provenance(prompt, record["output_node_id"], loader)
    store.sha(record["ckpt_sha256"])
    for polarity in ("positive", "negative"):
        if polarity in sampling and sampling[polarity] != record.get(
            "resolved_" + polarity
        ):
            raise WidgetConflict(polarity)
    if select(sampling, SAMPLING) != record["sampling"] or record.get(
        "incomplete_fields"
    ):
        return False
    nodes = {str(n["id"]): n for n in workflow["nodes"]}
    links = {link[0]: link for link in workflow["links"]}
    for key, item in prompt.items():
        node = nodes[key]
        if node["type"] != item["class_type"] or node.get("mode", 0) != 0:
            return False
        check_widgets(node, item["inputs"])
        ports = {
            port["name"]: (idx, port.get("link"))
            for idx, port in enumerate(node.get("inputs", []))
        }
        for field, value in item["inputs"].items():
            if isinstance(value, list):
                idx, wire = ports[field]
                _, origin, slot, target, port, _ = links[wire]
                if [str(origin), slot] != value or str(target) != key or port != idx:
                    return False
    snapshot = record["snapshot"]
    original = json.loads(prompt[loader]["inputs"]["snapshot"])
    if (
        ckpt != record.get("ckpt_name")
        or not record.get("ckpt_sha256")
        or project({"snapshot": original})["snapshot"] != snapshot
        or json.loads(nodes[loader]["widgets_values"][0]) != original
        or len(nodes) != len(workflow["nodes"])
        or not workflow.get("links")
    ):
        return False
    expected = [
        (r["row_id"], r["sha256"], r["strength_model"], r["strength_clip"])
        for r in snapshot["rows"]
        if r["enabled"] and (r["strength_model"] or r["strength_clip"])
    ]
    return expected == [
        (r["row_id"], r["sha256"], r["effective_m"], r["effective_c"])
        for r in record["applied_rows"]
    ]


def flat_rows(prompt, params, unknown=None):
    rows = []
    for node in prompt.values():
        if node.get("class_type") == "LoraLoader":
            item = node["inputs"]
            rows.append(
                (item["lora_name"], item["strength_model"], item["strength_clip"])
            )
    if not rows and isinstance(params, str):
        for name, m in re.findall(
            r"<lora:([^:<>]+):([-+]?[0-9]+(?:\.[0-9]+)?)>", params, re.IGNORECASE
        ):
            rows.append((name, float(m), float(m)))
    result = []
    for name, m, c in rows:
        if not relative_name(name) or not name.lower().endswith(".safetensors"):
            if unknown is not None and "模型路径无法保留" not in unknown:
                unknown.append("模型路径无法保留")
            continue
        result.append(
            {
                "row_id": str(uuid.uuid4()),
                "name": name,
                "enabled": True,
                "strength_model": m,
                "strength_clip": c,
            }
        )
    return result


def workflow_copy(workflow, snapshot):
    # Keep only ordinary graph data. Never forward extension state, authorizations
    # or a second named snapshot that can override the reviewed widget value.
    graph = {
        k: workflow[k]
        for k in ("last_node_id", "last_link_id", "links", "version")
        if k in workflow
    }
    graph["nodes"] = []
    for item in workflow["nodes"]:
        node = {
            k: item[k]
            for k in (
                "id",
                "type",
                "pos",
                "size",
                "order",
                "mode",
                "inputs",
                "outputs",
                "widgets_values",
            )
            if k in item
        }
        if node["type"] == "LoraReaderLoader":
            node["widgets_values"] = [json.dumps(snapshot)]
        graph["nodes"].append(node)
    return graph


def inspect_png(raw):
    with Image.open(io.BytesIO(raw), formats=["PNG"]) as img:
        info = img.info
        img.verify()
    prompt = chunk(info, "prompt")
    workflow = chunk(info, "workflow")
    source = chunk(info, "lr_atelier")
    reference = {"level": "reference_only", "unknown": ["无可靠配方，请手动核对关联"]}
    try:
        unknown = []
        precise = False
        snapshots = [
            json.loads(n["inputs"]["snapshot"])
            for n in prompt.values()
            if n.get("class_type") == "LoraReaderLoader"
        ]
        # Check before project() drops unsupported fields, including when the
        # embedded take already lost a curve still present in the prompt.
        embedded = source.get("snapshot", {})
        if any(
            row.get("strength_schedule") is not None
            for doc in [embedded, *snapshots]
            for row in doc.get("rows", [])
            if isinstance(row, dict)
        ) or any(
            row.get("schedule_active")
            for row in source.get("applied_rows", [])
            if isinstance(row, dict)
        ):
            return {"level": "reference_only", "unknown": ["无法无损还原曲线"]}
        if source.get("schema_version") == 1 and isinstance(embedded.get("rows"), list):
            record = project(source)
            precise = True
            if set(source) - set(record):
                unknown.append("未知扩展字段已忽略")
        else:
            if len(snapshots) == 1:
                doc = snapshots[0]
                precise = True
            else:
                rows = flat_rows(prompt, info.get("parameters"), unknown)
                if not rows:
                    return (
                        {"level": "reference_only", "unknown": unknown}
                        if unknown
                        else reference
                    )
                doc = {"schema_version": 1, "engine": "native", "rows": rows}
                unknown.extend(["文件身份", "角色与词源", "执行顺序与支路"])
            record = project({"snapshot": doc})
        # Older writers could silently lose rows even on a words-only branch.
        # Compare only with the specific Loader that supplied this take.
        if source.get("node_id") is not None and not record["snapshot"]["rows"]:
            loader = prompt.get(str(source["node_id"]), {})
            if loader.get("class_type") == "LoraReaderLoader" and json.loads(
                loader["inputs"]["snapshot"]
            ).get("rows"):
                return {
                    "level": "reference_only",
                    "unknown": ["原记录缺失模型路径或行标识"],
                }
        unknown.extend(record["incomplete_fields"])
        if {"snapshot_rows", "applied_rows"}.intersection(unknown):
            unknown.append("模型路径或行标识无法保留")
            if not record["snapshot"]["rows"]:
                return {"level": "reference_only", "unknown": unknown}
        if not record["snapshot"]["rows"] and not any(
            record["snapshot"].get(k) for k in ("scene", "negative")
        ):
            return reference
        if not valid_snapshot(record["snapshot"]):
            return reference
        for row in record["snapshot"]["rows"]:
            if not row.get("sha256"):
                unknown.append(row["name"] + " · 文件身份未知")
        result = {
            "level": "restorable_combo",
            "record": record,
            "unknown": unknown,
            "layered": precise,
        }
        try:
            if compatible(record, prompt, workflow):
                # No capabilities are accepted from a file. Only allow known node
                # kinds in a copy, never execute it or import plugin permissions.
                kinds = {
                    "LRProof",
                    "LoraReaderLoader",
                    "CheckpointLoaderSimple",
                    "KSampler",
                    "EmptyLatentImage",
                    "CLIPTextEncode",
                    "VAEDecode",
                }
                if sum(
                    n["type"] == "LoraReaderLoader" for n in workflow["nodes"]
                ) == 1 and all(n["type"] in kinds for n in workflow["nodes"]):
                    result.update(
                        level="recoverable_workflow",
                        workflow=workflow_copy(workflow, record["snapshot"]),
                    )
                    return result
        except WidgetConflict as conflict:
            unknown.append(f"工作流参数冲突 · {conflict}")
        except INVALID:
            pass
        unknown.append("工作流或执行来源未核准")
        if not record.get("sampling"):
            unknown.append("生成设置")
        return result
    except INVALID:
        return reference


def action(method, route, params):
    import folder_paths

    if route == "checkpoint":
        return {"ckpt_sha256": checkpoint_sha(params["name"])}
    root = Path(folder_paths.get_output_directory()).resolve()
    if route == "result":
        record, _, image = resolve_proof(params["proof_handle"])
        return {"record": record, "image_sha256": image}
    db = archive()
    if route == "history":
        if method == "GET":
            return {
                "items": db.history(
                    params["lora_sha256"],
                    params.get("partner"),
                    params.get("favorites") == "1",
                    params.get("offset", 0),
                ),
                "enabled": db.enabled(),
            }
        if "enabled" in params:
            return {"enabled": db.enabled(params["enabled"])}
        key = params["proof_id"]
        if "path" in params:
            db.rebind(key, root, params["path"])
        else:
            db.favorite(key, params["favorite"])
        return {"ok": True}
    if route == "thumbnail":
        row = db.get(params["proof_id"])
        path = store.output(root, row["path"])
        if store.digest(path) != row["image"]:
            raise ValueError("原图已变化")
        with Image.open(path, formats=["PNG"]) as image:
            image.thumbnail((360, 360))
            buf = io.BytesIO()
            image.convert("RGB").save(buf, "JPEG", quality=88)
            return buf.getvalue()
    if route == "weight-memory":
        if method == "POST":
            db.remember(params["proof_id"], params["lora_sha256"])
            return {"ok": True}
        return {
            "items": db.weights(
                params["lora_sha256"], params.get("ckpt_sha256"), params["engine"]
            )
        }
    raise ValueError("未知请求")


def register_routes(routes):
    from server import PromptServer

    if getattr(PromptServer.instance, "app", None) is None:
        return
    from aiohttp import web
    from comfy.cli_args import args

    if __package__:
        from .security import guard
    else:
        from security import guard
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

    async def handle(request):
        route = request.path.split("/")[-1]
        try:
            guard(
                request.headers,
                request.host,
                request.scheme,
                request.remote,
                args.listen,
                True,
            )
        except (ValueError, PermissionError):
            return web.json_response({"error": "仅允许本机同源访问"}, status=403)
        try:
            if route == "inspect-png":
                if request.content_type != "image/png":
                    raise web.HTTPUnsupportedMediaType()
                raw = bytearray()
                async for block in request.content.iter_chunked(65536):
                    raw.extend(block)
                    if len(raw) > 64 * 1024 * 1024:
                        raise ValueError("PNG 超过 64 MiB")
                result = await asyncio.to_thread(inspect_png, raw)
            else:
                if (
                    request.method == "POST"
                    and request.content_type != "application/json"
                ):
                    raise web.HTTPUnsupportedMediaType()
                params = (
                    dict(request.query)
                    if request.method == "GET"
                    else await request.json()
                )
                if not isinstance(params, dict):
                    raise ValueError("需要对象")
                result = await asyncio.to_thread(action, request.method, route, params)
            if isinstance(result, bytes):
                return web.Response(
                    body=result, content_type="image/jpeg", headers=headers
                )
            return web.json_response(result, headers=headers)
        except (
            OSError,
            sqlite3.Error,
            Image.DecompressionBombError,
            RecursionError,
            SyntaxError,
            OverflowError,
        ):
            return web.json_response(
                {"error": "无法读取图片或本机记录，请检查文件和权限"}, status=400
            )
        except INVALID as exc:
            return web.json_response(
                {"error": str(exc) if isinstance(exc, ValueError) else "参数无效"},
                status=400,
            )

    for route in ("history", "weight-memory", "thumbnail", "checkpoint"):
        routes.get("/lorareader/v1/proof/" + route)(handle)
    for route in ("history", "weight-memory", "inspect-png", "result"):
        routes.post("/lorareader/v1/proof/" + route)(handle)
