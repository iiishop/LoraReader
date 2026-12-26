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


def render(recipe, assets, strict=False):
    words = {}
    if not isinstance(recipe.get("loras"), list):
        raise BadRequest("Expected loras")
    for item in recipe["loras"]:
        key = reference(item)
        current = assets.get(key)
        if not current:
            if strict:
                raise BadRequest("Unknown LoRA")
            item.update(missing=True, preview_path=None)
        else:
            item.update(current)
            item.pop("missing", None)
        weight = item.get("weight", item.get("config", {}).get("preferred_weight") or 1)
        try:
            weight = float(weight)
        except (ValueError, TypeError, OverflowError):
            raise BadRequest("Invalid weight")
        if not math.isfinite(weight):
            raise BadRequest("Invalid weight")
        item["weight"] = weight
        text = item.get("config", {}).get(
            "activation_text", item.get("activation_text", "")
        )
        item["activation_text"] = text
        words.update(
            dict.fromkeys(w.strip() for w in str(text).split(",") if w.strip())
        )
    recipe["activation_text"] = ", ".join(words)
    return recipe


def read(path, data, assets):
    pics = previews(path.parent)
    data.update(id=path.parent.name, preview_path=pics[0] if pics else None)
    return render(data, assets)


def write(root, data, assets, key=None):
    if key:
        path = folder(root, key)
        prior = load(path / "config.json")
        data = {**prior, **data, "created_at": prior.get("created_at")}
    else:
        key = str(uuid4())
        path = inside(root, "LoraCombine/" + key)
        data["created_at"] = int(time.time())
    data["id"] = key
    render(data, assets, True)
    path.mkdir(parents=True, exist_ok=True)
    save(path / "config.json", data)
    return read(path / "config.json", data, assets)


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
