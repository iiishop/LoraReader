"""Expose Comfy's exact registered LoRA names and bounded, metadata-free previews."""

import asyncio
import hashlib
import io
import os
import re
import stat
from pathlib import Path

from PIL import Image, ImageOps

_slots = asyncio.Semaphore(4)
_headers = {"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"}
_catalog = {}
_suffix = re.compile(r"(?i)(?:\.preview)?(?:[._-]\d+)?\.(?:png|jpe?g|webp)$")


def _locations(name, roots):
    import folder_paths

    if not name or "\0" in name or ":" in name or (os.sep == "/" and "\\" in name):
        return []
    if any(p in ("", ".", "..") for p in re.split(r"[\\/]", name)):
        return []
    selected = folder_paths.get_full_path("loras", name)
    if not selected:
        return []
    valid = []
    for root in roots:
        candidate = root / name
        if not candidate.is_file():
            continue
        if not candidate.resolve().is_relative_to(root):
            return []
        valid.append(candidate)
    return valid if valid and Path(selected).resolve() == valid[0].resolve() else []


def _roots():
    import folder_paths

    return tuple(Path(p).resolve() for p in folder_paths.get_folder_paths("loras"))


def _stamp(file):
    info = file.stat()
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _scan():
    import folder_paths

    roots = _roots()
    entries = {}
    directories = {}
    items = []
    for name in folder_paths.get_filename_list("loras"):
        try:
            paths = _locations(name, roots)
            if not paths:
                continue
            file = paths[0]
            if file.parent not in directories:
                directories[file.parent] = sorted(
                    p for p in file.parent.iterdir() if _suffix.search(p.name)
                )
            key = hashlib.sha256(repr((roots, name, _stamp(file))).encode()).hexdigest()
            pictures = []
            for image in directories[file.parent]:
                if image.name.startswith(file.stem) and _suffix.fullmatch(
                    image.name[len(file.stem) :]
                ):
                    pictures.append(image)
            entries[key] = (name, file, pictures)
            items.append(
                {
                    "name": name,
                    "key": key,
                    "images": len(pictures),
                    "shadowed": len(paths) - 1,
                }
            )
        except (OSError, RuntimeError, ValueError):
            continue
    # A sidecar like a.1.jpg can belong to two registered stems. Never guess.
    from collections import Counter

    uses = Counter(p for _, _, pics in entries.values() for p in pics)
    for item in items:
        pics = entries[item["key"]][2]
        pics[:] = [p for p in pics if uses[p] == 1]
        item["images"] = len(pics)
    return entries, items


def _thumbnail(key, entry, index):
    name, file, pictures = entry
    roots = _roots()
    if (
        _locations(name, roots)[:1] != [file]
        or hashlib.sha256(repr((roots, name, _stamp(file))).encode()).hexdigest() != key
    ):
        return None
    image = pictures[index]
    if image.is_symlink() or image.resolve().parent != file.parent.resolve():
        return None
    info = image.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_size > 32 * 1024 * 1024:
        return None
    with Image.open(image, formats=("JPEG", "PNG", "WEBP")) as source:
        if source.width * source.height > 16_000_000:
            return None
        source.thumbnail((640, 640))
        preview = ImageOps.exif_transpose(source).convert("RGB")
        preview.info.clear()
        data = io.BytesIO()
        preview.save(data, format="JPEG", quality=86)
        return data.getvalue()


async def gallery(request):
    from aiohttp import web

    _guard(request, web)
    global _catalog
    entries, items = await asyncio.to_thread(_scan)
    _catalog = entries
    return web.json_response(items, headers=_headers)


async def thumbnail(request):
    from aiohttp import web

    _guard(request, web, local=True)
    key = request.query.get("key", "")
    entry = _catalog.get(key)
    try:
        index = int(request.query.get("index", "0"))
        if entry and 0 <= index < len(entry[2]):
            async with _slots:
                data = await asyncio.to_thread(_thumbnail, key, entry, index)
                if data:
                    return web.Response(
                        body=data, content_type="image/jpeg", headers=_headers
                    )
    except (
        ValueError,
        OSError,
        RuntimeError,
        Image.DecompressionBombError,
        SyntaxError,
    ):
        pass
    raise web.HTTPNotFound()


def _guard(request, web, local=False):
    from ipaddress import ip_address

    origin = request.headers.get("Origin")
    if request.headers.get("Sec-Fetch-Site", "same-origin") not in (
        "same-origin",
        "none",
    ) or (origin is not None and origin != f"{request.scheme}://{request.host}"):
        raise web.HTTPForbidden()
    if local:
        from comfy.cli_args import args

        try:
            if not all(
                ip_address(host).is_loopback
                for host in [request.remote, *args.listen.split(",")]
            ):
                raise web.HTTPForbidden()
        except ValueError:
            raise web.HTTPForbidden() from None


def register_routes(routes):
    routes.get("/lorareader/v1/gallery/models")(gallery)
    routes.get("/lorareader/v1/gallery/thumb")(thumbnail)
