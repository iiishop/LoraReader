import hashlib
import json
import math
import time
from urllib.parse import quote
from uuid import uuid4

from werkzeug.exceptions import BadRequest, Conflict, NotFound

from .files import IMAGES, inside, leaf, load, preview_url, safe_names, save


def folder(root, key):
    path = inside(root, "LoraCombine/" + leaf(key))
    if not inside(path, "config.json").is_file():
        raise NotFound()
    return path


def configs(root):
    parent = inside(root, "LoraCombine")
    if parent.is_dir():
        for child in sorted(parent.iterdir()):
            if child.is_symlink() or not child.is_dir():
                continue
            path = inside(parent, child.name + "/config.json")
            if path.is_file():
                yield path, load(path)


def previews(path):
    return [
        f"/combination-preview/{quote(path.name)}/{quote(n)}"
        for n in sorted(safe_names(path))
        if n.lower().endswith((".png", ".webp"))
    ]


def reference(item):
    if not isinstance(item, dict):
        raise BadRequest()
    if any(
        not isinstance(item.get(k, ""), str)
        for k in ("rel_path", "relative_path", "name")
    ):
        raise BadRequest("Invalid LoRA reference")
    if item.get("rel_path"):
        return item["rel_path"].replace("\\", "/")
    # A bare filename cannot identify the root copy over a nested namesake.
    if "relative_path" not in item:
        return ""
    return "/".join(
        filter(
            None,
            [
                item.get("relative_path", "").replace("\\", "/").strip("/"),
                item.get("name", ""),
            ],
        )
    )


def relocated(root, src, dst, pics):
    updates = {}
    rel = dst.relative_to(root)
    directory = rel.parent.as_posix() if dst.parent != root else ""
    for path, recipe in configs(root):
        for item in recipe.get("loras", []):
            if reference(item) == src.relative_to(root).as_posix():
                item.update(
                    relative_path=directory,
                    rel_path=rel.as_posix(),
                    preview_path=preview_url(directory, pics[0]) if pics else None,
                )
                updates[path.relative_to(root).as_posix()] = recipe
    return updates


def revision(folder):
    """Called under the library lock. Include file identity for same-name replacements."""
    digest = hashlib.sha256((folder / "config.json").read_bytes())
    for name in sorted(safe_names(folder)):
        if name == "config.json" or name.lower().endswith((".png", ".webp")):
            stat = (folder / name).stat()
            digest.update(
                json.dumps(
                    [
                        name,
                        stat.st_ino,
                        stat.st_size,
                        stat.st_mtime_ns,
                        stat.st_ctime_ns,
                    ]
                ).encode()
            )
    return digest.hexdigest()


def read(path, data, assets):
    # A projection for the UI only. Never persist sidecar defaults or scan metadata.
    pics = previews(path.parent)
    result = dict(
        data,
        id=path.parent.name,
        preview_path=pics[0] if pics else None,
        revision=revision(path.parent),
        loras=[],
    )
    words = {}
    if not isinstance(data.get("loras"), list):
        raise BadRequest("Expected loras")
    for index, original in enumerate(data["loras"]):
        key = reference(original)
        current = assets.get(key)
        item = dict(original, rel_path=key, source_index=index)
        if current:
            item.update(current)
            item.pop("missing", None)
        else:
            item.update(missing=True, preview_path=None)
        config = item.get("config")
        text = item.get("activation_text", "")
        if isinstance(config, dict):
            text = config.get("activation_text", text)
        item["activation_text"] = text
        for part in text if isinstance(text, list) else [text]:
            if isinstance(part, str):
                words.update(
                    dict.fromkeys(w.strip() for w in part.split(",") if w.strip())
                )
        result["loras"].append(item)
    result["activation_text"] = ", ".join(words)
    return result


def members(incoming, prior, assets):
    if not isinstance(incoming, list):
        raise BadRequest("Expected loras")
    by_path = {reference(item): i for i, item in enumerate(prior)}
    used = set()
    seen = set()
    result = []
    for item in incoming:
        key = reference(item)
        if key and key in seen:
            raise BadRequest("Duplicate LoRA")
        seen.add(key)
        # Explicit source_index survives a user-directed relink of a missing file.
        index = item.get("source_index", by_path.get(key))
        if index is not None:
            if type(index) is not int or not 0 <= index < len(prior) or index in used:
                raise Conflict("Invalid recipe member")
            used.add(index)
            record = prior[index].copy()
        else:
            record = {
                k: v for k, v in item.items() if k not in ("source_index", "weight")
            }
        if index is None or reference(record) != key:
            if key not in assets:
                raise BadRequest("Unknown LoRA")
            asset = assets[key]
            record.update(
                rel_path=key, name=asset["name"], relative_path=asset["relative_path"]
            )
            if index is not None:
                record.update(
                    base_name=asset["base_name"], preview_path=asset["preview_path"]
                )
        if "weight" in item and (
            "weight" not in record or item["weight"] != record["weight"]
        ):
            weight = item["weight"]
            if type(weight) not in (float, int) or (
                isinstance(weight, float) and not math.isfinite(weight)
            ):
                raise BadRequest("Invalid weight")
            record["weight"] = weight
        result.append(record)
    return result


def write(root, data, assets, key=None):
    prior = {}
    if key:
        path = folder(root, key)
        prior = load(path / "config.json")
    else:
        key = str(uuid4())
        path = inside(root, "LoraCombine/" + key)
        prior = {"id": key, "created_at": int(time.time())}
    stored = prior.copy()
    for field, value in data.items():
        if field not in {
            "id",
            "created_at",
            "revision",
            "library_id",
            "preview_path",
            "activation_text",
            "loras",
        }:
            stored[field] = value
    if "loras" in data:
        stored["loras"] = members(data["loras"], prior.get("loras", []), assets)
    if not isinstance(stored.get("loras"), list):
        raise BadRequest("Expected loras")
    path.mkdir(parents=True, exist_ok=True)
    if stored != prior:
        save(path / "config.json", stored)
    return read(path / "config.json", stored, assets)


def delete(path):
    # Never recursively remove unrelated files from a user-owned folder.
    files = list(path.iterdir())
    if any(
        p.is_symlink()
        or not p.is_file()
        or (p.name != "config.json" and p.suffix.lower() not in IMAGES)
        for p in files
    ):
        raise Conflict("Unexpected files in recipe")
    for p in sorted(files, key=lambda p: p.name == "config.json"):
        p.unlink()
    path.rmdir()
