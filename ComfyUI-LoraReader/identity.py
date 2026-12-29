"""Registered execution names and Reader resources meet only by file identity."""

import hashlib
import os
import re
from collections import defaultdict
from pathlib import Path
from threading import Lock

_DEVICE = re.compile(
    r"CON|PRN|AUX|NUL|CONIN\$|CONOUT\$|(?:COM|LPT)[1-9¹²³]", re.IGNORECASE
)


def relative(name):
    if not isinstance(name, str) or re.search(r'[\x00-\x1f<>:"\\|?*]', name):
        raise ValueError("无效相对路径")
    for part in name.split("/"):
        if (
            not part
            or part.endswith((" ", "."))
            or _DEVICE.fullmatch(part.split(".")[0].rstrip())
        ):
            raise ValueError("无效路径段")
    return name


def legacy(name, registered):
    if not isinstance(name, str) or name.startswith("\\"):
        raise ValueError("无效旧路径")
    key = relative(name.replace("\\", "/").removeprefix("/"))
    if key not in registered:
        raise ValueError("旧路径未注册")
    return key


def reader_key(record):
    if record.get("rel_path"):
        return relative(record["rel_path"])
    folder = record.get("relative_path")
    if not isinstance(folder, str):
        raise TypeError("仅文件名不能定位 Reader 资源")
    return relative((folder + "/" if folder else "") + record["name"])


def _inside(root, name):
    path = (root / name).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise ValueError("文件越界或不可读")
    return path


def _id(stat):
    return stat.st_dev, stat.st_ino


_cache = {}
_lock = Lock()


def digest(path, force=False):
    def version(st):
        return (*_id(st), st.st_size, st.st_mtime_ns, st.st_ctime_ns)

    with path.open("rb") as stream:
        key = version(os.fstat(stream.fileno()))
        with _lock:
            result = None if force else _cache.get(key)
        if result is None:
            result = hashlib.file_digest(stream, "sha256").hexdigest()
        if version(os.fstat(stream.fileno())) != key or version(path.stat()) != key:
            raise ValueError("计算摘要期间文件已变化")
        with _lock:
            if len(_cache) >= 8192:
                _cache.clear()
            _cache[key] = result
        return result


class Registry:
    @classmethod
    def current(cls):
        import folder_paths

        return cls(
            folder_paths.get_folder_paths("loras"),
            folder_paths.get_filename_list("loras"),
        )

    def __init__(self, roots, names, separator=os.sep):
        self.registered = {}
        self.files = {}
        self.visible = defaultdict(list)
        self.hidden = defaultdict(list)
        roots = [Path(r).resolve() for r in roots]
        for raw in names:
            try:
                name = relative(raw.replace(separator, "/"))
                for root in roots:
                    if not (root / name).is_file():
                        continue
                    path = _inside(root, name)
                    key = _id(path.stat())
                    if name in self.files:
                        self.hidden[key].append(name)
                    else:
                        self.files[name] = (root, path)
                        self.registered[name] = raw
                        self.visible[key].append(name)
            except (ValueError, TypeError, OSError, RuntimeError):
                continue

    def execution_name(self, name):
        return self.registered.get(name, name)

    def sha(self, name, force=False):
        root, path = self.files[name]
        if _inside(root, name) != path:
            raise ValueError("注册路径已变化")
        return digest(path, force)

    def catalog(self, root, records):
        root = root.resolve()
        rows = []
        remaining = set(self.files)
        for record in records:
            try:
                rel = reader_key(record)
                key = _id(_inside(root, rel).stat())
            except (ValueError, TypeError, OSError, RuntimeError):
                continue
            names = self.visible.get(key, [])
            remaining.difference_update(names)
            status = "reader_only"
            if names:
                status = "matched" if len(names) == 1 else "ambiguous"
            elif key in self.hidden:
                status = "shadowed"
            rows.append(
                {
                    "rel_path": rel,
                    "name": self.execution_name(names[0]) if len(names) == 1 else None,
                    "status": status,
                    "candidates": names or self.hidden.get(key, []),
                    "has_preview": bool(record.get("has_preview")),
                    "config": record.get("config", {}),
                }
            )
        rows.extend(
            {"name": self.execution_name(n), "rel_path": None, "status": "comfy_only"}
            for n in sorted(remaining)
        )
        return rows
