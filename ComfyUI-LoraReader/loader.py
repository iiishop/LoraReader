"""Native stack execution. The desktop application is never imported."""

import hashlib
import re
from functools import lru_cache
from pathlib import Path

if __package__:
    from . import naiba_adapter as adapter
    from .schema import encode, join, make_take, parse_snapshot, relative, text, words
else:
    import naiba_adapter as adapter
    from schema import encode, join, make_take, parse_snapshot, relative, text, words


def identity(name, names):
    import folder_paths

    if relative(name) not in names:
        raise ValueError(f"Missing LoRA: {name}")
    path = folder_paths.get_full_path("loras", name)
    if not path:
        raise ValueError(f"Missing LoRA: {name}")
    path = Path(path)
    for root in folder_paths.get_folder_paths("loras"):
        if Path(root) / name == path and path.resolve().is_relative_to(
            Path(root).resolve()
        ):
            s = path.stat()
            return path, s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns
    raise ValueError(f"Outside registered folder: {name}")


@lru_cache(maxsize=256)
def digest(key):
    with key[0].open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def bind(name, names, force=False):
    key = identity(name, names)
    sha = (digest.__wrapped__ if force else digest)(key)
    if identity(name, names) != key:
        raise ValueError(f"File changed: {name}")
    return sha


def prepare(doc, model, clip):
    import folder_paths

    only = doc.get("words_only", False)
    if type(only) is not bool or only != (model is None and clip is None):
        raise ValueError("Connect MODEL or CLIP, or disconnect both and enable 只取词")
    names = set(folder_paths.get_filename_list("loras"))
    seen = set()
    ids = set()
    records = []
    preset = []
    sources = {}
    for i, row in enumerate(doc["rows"], 1):
        name = relative(row["name"])
        key = text(row["row_id"])
        label = f"#{i} {name}"
        if not key or key in ids or type(row["enabled"]) is not bool:
            raise ValueError(f"{label}: invalid row")
        ids.add(key)
        curve = adapter.scheduled(row)
        if curve and model is None:
            raise ValueError("VisualLoRALoader 曲线需要连接 MODEL")
        m, c = row["strength_model"], row["strength_clip"]
        if any(type(x) not in (float, int) or not -100 <= x <= 100 for x in (m, c)):
            raise ValueError(f"{label}: M/C must be finite in [-100,100]")
        active = row["enabled"] and bool(m or c or curve)
        em = m if active and model is not None else 0
        ec = c if active and clip is not None else 0
        warnings = []
        sha = row.get("sha256")
        if sha and not re.fullmatch("[0-9a-f]{64}", text(sha)):
            raise ValueError(f"{label}: invalid SHA256")
        if row["enabled"]:
            if active and not only and not (em or ec or curve):
                raise ValueError(f"{label}: weight only on disconnected port")
            actual = bind(name, names)
            if sha != actual:
                raise ValueError(f"{label}: confirm file identity before loading")
            if sha in seen:
                raise ValueError(f"{label}: duplicate SHA256")
            seen.add(sha)
        elif name not in names:
            warnings.append("disabled missing file")
        item = {
            k: row[k] for k in ("name", "enabled", "strength_model", "strength_clip")
        }
        if sha:
            item["sha256"] = sha
        if row.get("strength_schedule") is not None:
            item["strength_schedule"] = row["strength_schedule"]
        preset.append(item)
        mode = row.get("trigger_mode", "both")
        if mode not in ("both", "core_only", "costume_only", "manual"):
            raise ValueError(f"{label}: unknown trigger mode")
        emitted = []
        if active and mode != "manual" and not doc.get("preserve_original_prompt"):
            for layer, field in (
                ("core_only", "trigger_words"),
                ("costume_only", "costume_words"),
                ("extra", "extra_triggers"),
            ):
                if layer != "extra" and mode not in ("both", layer):
                    continue
                value = row.get(field, "")
                if layer == "costume_only":
                    costume = row.get("copied_costume") or row.get("costume")
                    if isinstance(costume, dict):
                        value = costume.get("prompt", value)
                for word in words(value):
                    if word:
                        sources.setdefault(word, []).append(
                            {"row_id": key, "layer": layer}
                        )
                        emitted.append(word)
        records.append(
            dict(
                item,
                row_id=key,
                engine="native",
                schedule_active=curve,
                effective_model=em,
                effective_clip=ec,
                loaded=active and not only,
                words=emitted,
                costume_source="copy"
                if row.get("copied_costume")
                else "costume"
                if row.get("costume")
                else None,
                emits_words=bool(emitted),
                warnings=warnings,
            )
        )
    return preset, records, sources, names


class LoraReaderLoader:
    CATEGORY = "LoraReader"
    FUNCTION = "load"
    RETURN_TYPES = ("MODEL", "CLIP", *("STRING",) * 6, "LR_TAKE")
    RETURN_NAMES = (
        "model",
        "clip",
        "lora_names",
        "preset_json",
        "lora_info",
        "trigger_words",
        "positive",
        "negative",
        "take",
    )

    @classmethod
    def INPUT_TYPES(cls):
        default = encode(
            {
                "schema_version": 1,
                "snapshot_id": "",
                "name": "",
                "engine_capabilities": {},
                "preserve_original_prompt": False,
                "original_positive": "",
                "source_recipe": None,
                "library_ref": None,
                "excluded_terms": [],
                "engine": "native",
                "rows": [],
                "scene": "",
                "negative": "",
                "words_only": False,
            }
        )
        wire = ("STRING", {"forceInput": True})
        return {
            "required": {
                "snapshot": (
                    "STRING",
                    {"default": default, "multiline": True, "dynamicPrompts": False},
                )
            },
            "optional": {
                "model": ("MODEL",),
                "clip": ("CLIP",),
                "scene_in": wire,
                "negative_in": wire,
            },
            "hidden": {
                "unique_id": "UNIQUE_ID",
                "prompt": "PROMPT",
                "extra_pnginfo": "EXTRA_PNGINFO",
            },
        }

    @classmethod
    def IS_CHANGED(cls, **kwargs):
        # Every execution must recheck files and issue a fresh take.
        return float("nan")

    def load(
        self,
        snapshot,
        model=None,
        clip=None,
        scene_in="",
        negative_in="",
        unique_id=None,
        prompt=None,
        extra_pnginfo=None,
    ):
        from nodes import LoraLoader

        doc = parse_snapshot(snapshot)
        preset, records, sources, names = prepare(doc, model, clip)
        triggers = ", ".join(sources)
        positive = (
            join(doc.get("original_positive", ""), scene_in)
            if doc.get("preserve_original_prompt")
            else join(triggers, doc.get("scene", ""), scene_in)
        )
        negative = join(doc.get("negative", ""), negative_in)
        curved = any(r["schedule_active"] for r in records)
        adapter.guard_graph(prompt, unique_id, curved, records)
        visual = curved or doc["engine"] == "naiba_visual"
        applied = [r["name"] for r in records if r["loaded"]]
        if visual:
            for r in records:
                r["engine"] = "naiba_visual"
                if r["loaded"] and bind(r["name"], names) != r["sha256"]:
                    raise ValueError(f"File changed before loading: {r['name']}")
            model, clip = adapter.delegate(preset, model, clip, applied)
        for r in records:
            if not r["loaded"]:
                continue
            name = r["name"]
            if not visual:
                if bind(name, names) != r["sha256"]:
                    raise ValueError(f"File changed before loading: {name}")
                model, clip = LoraLoader().load_lora(
                    model, clip, name, r["effective_model"], r["effective_clip"]
                )
            if bind(name, names) != r["sha256"]:
                raise ValueError(f"File changed during loading: {name}")
        take = make_take(
            doc,
            records,
            sources,
            unique_id,
            prompt,
            extra_pnginfo,
            model,
            clip,
            scene_in,
            negative_in,
            positive,
            negative,
        )
        if visual:
            take.update(engine="naiba_visual", engine_version=adapter.VERSION)
        return (
            model,
            clip,
            encode(applied),
            encode(preset),
            encode(records),
            triggers,
            positive,
            negative,
            take,
        )
