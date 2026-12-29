"""Library-relative names and atomic JSON persistence."""

import json
import ntpath
import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlencode

from werkzeug.exceptions import BadRequest, Conflict, Forbidden, NotFound

IMAGES = {".png", ".webp"}
ALIASES = {"activation_text": "activation text", "preferred_weight": "preferred weight"}


def leaf(name):
    if (
        not isinstance(name, str)
        or not name
        or any(c in name for c in "/\\:\0")
        or name.endswith((" ", "."))
        or getattr(
            ntpath,
            "isreserved",
            lambda x: x.partition(".")[0].upper() in {"AUX", "CON", "NUL", "PRN"},
        )(name)
    ):
        raise Forbidden("Invalid file name")
    return name


def inside(root, rel=""):
    if rel in ("", "/"):
        return root
    if not isinstance(rel, str):
        raise BadRequest()
    path = root
    for part in rel.split("/"):
        path = path / leaf(part)
        resolved = path.resolve()
        if path.is_symlink() or resolved != path or not resolved.is_relative_to(root):
            raise Forbidden("Outside library")
    return path


def directory(root, rel):
    path = inside(root, rel)
    if path != root and path.relative_to(root).parts[0].lower() == "loracombine":
        raise Forbidden()
    if not path.is_dir():
        raise NotFound()
    return path


def load(path, default=None):
    if not path.exists() and default is not None:
        return default
    return decode_object(path.read_text(encoding="utf-8-sig"))


def decode_object(text):
    record = json.loads(text)
    if not isinstance(record, dict):
        raise json.JSONDecodeError("Expected an object", "", 0)
    return record


def save(path, record, *, compact=False):
    temp = None
    try:
        with NamedTemporaryFile(
            dir=path.parent, delete=False, mode="w", encoding="utf8"
        ) as out:
            temp = Path(out.name)
            if compact:
                out.write(
                    json.dumps(
                        record,
                        ensure_ascii=False,
                        allow_nan=False,
                        separators=(",", ":"),
                    )
                )
            else:
                json.dump(record, out, ensure_ascii=False, indent=2, allow_nan=False)
            out.flush()
            os.fsync(out.fileno())
        temp.replace(path)
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def stem(name):
    if not isinstance(name, str):
        raise BadRequest()
    return leaf(name.removesuffix("."))


def model_path(folder, name):
    path = inside(folder, stem(name) + ".safetensors")
    if not path.is_file():
        raise NotFound()
    return path


def preview_url(folder, name):
    return "/preview?" + urlencode({"path": folder, "file": name})


def images(files):
    """An exact model stem owns its image before a numbered sibling."""
    groups = {}
    for name in files:
        base, _, ext = name.rpartition(".")
        if "." + ext.lower() not in IMAGES:
            continue
        prefix, _, number = base.rpartition("_")
        if base + ".safetensors" not in files and number.isascii() and number.isdigit():
            base = prefix
            order = int(number)
        else:
            order = -1
        groups.setdefault(base, []).append((order, name))
    return {key: [name for _, name in sorted(items)] for key, items in groups.items()}


def safe_names(folder):
    return {p.name for p in folder.iterdir() if not p.is_symlink() and p.is_file()}


def move_batch(root, state, pairs, updates):
    # Journal lives outside the library. Replay on the next request after interruption.
    journal = state / "pending.json"
    moves = [
        (a.relative_to(root).as_posix(), b.relative_to(root).as_posix())
        for a, b in pairs
    ]
    vacated = set()
    for a, b in pairs:
        if a.parent.stat().st_dev != b.parent.stat().st_dev:
            raise Conflict("Cross-device moves are unsupported")
        if b.exists() and b not in vacated:
            raise Conflict("Destination exists")
        vacated.add(a)
    save(journal, {"root": str(root), "moves": moves, "updates": updates})
    recover(root, state)


def recover(root, state):
    journal = state / "pending.json"
    if not journal.exists():
        return
    plan = load(journal)
    if plan["root"] != str(root):
        raise Conflict("Pending operation on another library")
    while plan["moves"]:
        a, b = (inside(root, x) for x in plan["moves"][0])
        if a.is_file() and not b.exists():
            a.rename(b)
        elif a.exists() or not b.is_file():
            raise Conflict("Pending rename conflict")
        plan["moves"].pop(0)
        save(journal, plan)
    for rel, record in plan["updates"].items():
        save(inside(root, rel), record)
    journal.unlink()
