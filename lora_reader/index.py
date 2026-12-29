"""Disposable per-library index. JSON sidecars and image membership are checked on every scan."""

import hashlib
import json
import os
import re
import sqlite3
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from dataclasses import dataclass
from itertools import groupby
from pathlib import Path
from stat import S_ISREG

from werkzeug.exceptions import BadRequest

from .files import ALIASES, IMAGES, decode_object, directory, images, load, preview_url
from .safetensors_meta import identify, read_header


def term(value):
    if value is not None and not isinstance(value, str):
        raise BadRequest("Expected search text")
    return re.sub(r"[\s-]+", "_", (value or "").strip().lower())


def clicks(state):
    data = load(state / "clicks.json", {})
    if "global" not in data and "search" not in data:
        data = {"global": data}
    data.setdefault("global", {})
    data.setdefault("search", {})
    return data


def validate_text(record):
    # JSON escapes can decode to lone surrogates that SQLite TEXT rejects.
    for value in search_values(record):
        value.encode("utf-8")


def invalid_header():
    return dict(error="invalid_header", **identify({}, [])), ""


def parse(path):
    try:
        meta, keys, digest = read_header(path)
        validate_text(meta)
        return dict(meta, **identify(meta, keys)), digest
    except (ValueError, RecursionError):
        return invalid_header()


@contextmanager
def sidecar_directory(folder):
    # Pin each component without following links, even if an ancestor was
    # replaced after discovery. Keep only one directory open per worker.
    if (
        not folder.is_absolute()
        or os.open not in os.supports_dir_fd
        or not hasattr(os, "O_NOFOLLOW")
        or not hasattr(os, "O_DIRECTORY")
    ):
        yield None
        return
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_PATH", os.O_RDONLY)
    fd = os.open(folder.anchor, flags)
    try:
        for part in folder.parts[1:]:
            child = os.open(part, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def read_sidecar(path, directory_fd):
    if directory_fd is None:
        if path.resolve() != path:
            raise OSError("Sidecar path changed during scan")
        return load(path)

    def opener(name, flags):
        return os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=directory_fd)

    with open(path.name, encoding="utf-8-sig", opener=opener) as stream:
        if not S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise OSError("Sidecar is no longer a regular file")
        return decode_object(stream.read())


def sidecar(path, meta):
    return sidecar_snapshot(path, meta, None)[0]


def sidecar_snapshot(path, meta, directory_fd):
    # Enumeration is only a hint. Absence at open time must clear both the
    # search text and the presence flag, without masking other I/O failures.
    try:
        config = read_sidecar(path, directory_fd) if path else {}
        validate_text(config)
    except FileNotFoundError:
        path = None
        config = {}
    except (ValueError, RecursionError):
        return {"error": "invalid_sidecar"}, True
    for key, alias in ALIASES.items():
        if alias in config:
            config[key] = config.pop(alias)
    config.setdefault(
        "activation_text",
        meta.get("modelspec.trigger_phrase", meta.get("ss_trigger_words", "")),
    )
    return config, path is not None


def scan(root, state, args, folder=None, *, ephemeral=False, directories=None):
    if ephemeral:
        with closing(sqlite3.connect(":memory:")) as db:
            return synchronize(db, root, state, args, folder, directories)
    db_path = state / (hashlib.sha256(str(root).encode()).hexdigest() + ".sqlite")
    for attempt in range(2):
        try:
            with closing(sqlite3.connect(db_path)) as db, db:
                return synchronize(db, root, state, args, folder, directories)
        except sqlite3.DatabaseError as exc:
            if attempt or getattr(exc, "sqlite_errorcode", None) not in (
                sqlite3.SQLITE_CORRUPT,
                sqlite3.SQLITE_NOTADB,
            ):
                raise
            db_path.unlink(missing_ok=True)


MAX_WORKERS = 2


@dataclass(slots=True)
class ScanJob:
    path: Path
    rel: str
    stat: os.stat_result
    side: Path | None
    old: tuple | None
    changed: bool
    pics: list[str]


def search_values(value):
    if isinstance(value, dict):
        for child in value.values():
            yield from search_values(child)
    elif isinstance(value, list):
        for child in value:
            yield from search_values(child)
    elif value is not None:
        yield str(value)


def prepare(job, directory_fd=None):
    path, rel, stat = job.path, job.rel, job.stat
    if job.changed:
        if path.resolve() != path:
            raise OSError("Model path changed during scan")
        meta, digest = parse(path)
        raw = json.dumps(meta)
    else:
        raw, digest = job.old[4:6]
        # Older indexes may contain a malformed trigger hidden by a sidecar.
        try:
            meta = json.loads(raw)
            validate_text(meta)
        except UnicodeEncodeError:
            meta, digest = invalid_header()
            raw = json.dumps(meta)
    config, has_config = sidecar_snapshot(job.side, meta, directory_fd)
    auto = {key: meta[key] for key in ("base_model", "model_info", "confidence")}
    if isinstance(config.get("base_model"), str) and config["base_model"]:
        meta.update(
            base_model=config["base_model"],
            confidence=1,
            model_info=["sidecar.base_model"],
        )
    elif meta["base_model"] in ("Unknown", "SDXL") and config.get("notes"):
        inferred = identify({"notes": config["notes"]}, [])
        if inferred["confidence"]:
            meta.update(inferred)
    if config.get("works_in_illustrious"):
        meta["model_info"] = [*meta["model_info"], "SDXL-Illustrious"]
    meta.update(created_time=stat.st_ctime, modified_time=stat.st_mtime)
    body = " ".join(
        str(v)
        for v in (
            rel,
            meta["base_model"],
            meta.get("ss_training_comment", ""),
            *search_values(config),
        )
    ).casefold()

    relative, pics = rel.rpartition("/")[0], job.pics
    covers = [preview_url(relative, n) for n in pics]
    item = {
        "name": path.name,
        "base_name": path.stem,
        "rel_path": rel,
        "relative_path": relative,
        "file_size": stat.st_size,
        "mtime_ns": stat.st_mtime_ns,
        "metadata": meta,
        "config": config,
        "has_config": has_config,
        "has_preview": bool(pics),
        "automatic": auto,
        "covers": covers,
        "preview_path": covers[0] if covers else None,
        "header_hash": digest,
    }
    return job, item, raw, body


def prepare_batch(jobs):
    ready = []
    for folder, group in groupby(
        jobs, lambda job: job.side.parent if job.side else None
    ):
        if folder is None:
            ready.extend(map(prepare, group))
        else:
            with sidecar_directory(folder) as fd:
                ready.extend(prepare(job, fd) for job in group)
    return ready


def prepare_all(jobs):
    # Distribute header misses first, even when most jobs only refresh sidecars.
    pending = [job for job in jobs if job.changed]
    pending.extend(job for job in jobs if not job.changed and job.side)
    if len(pending) <= 1:
        return prepare_batch(jobs)
    # Stripe the flattened library across a bounded number of futures.
    workers = min(MAX_WORKERS, len(pending))
    with ThreadPoolExecutor(max_workers=workers) as pool:
        batches = [
            pool.submit(prepare_batch, pending[i::workers]) for i in range(workers)
        ]
        ready = [prepare(job) for job in jobs if not job.changed and not job.side]
        for batch in batches:
            ready.extend(batch.result())
    return ready


def synchronize(db, root, state, args, folder, directories):
    db.execute(
        "CREATE TABLE IF NOT EXISTS assets(path TEXT PRIMARY KEY,mtime INTEGER,size INTEGER,meta TEXT,digest TEXT,body TEXT)"
    )
    db.execute(
        'CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(body, tokenize="trigram")'
    )
    cache = {row[1]: row for row in db.execute("SELECT rowid,* FROM assets")}
    counts = clicks(state)
    hits = counts["search"].get(term(args.get("search_term")), {})
    jobs = []
    results = {}

    force = args.get("force") in ("1", "true")
    pending = [(root, "")]
    while pending:
        here, relative = pending.pop()
        prefix = relative + "/" if relative else ""
        if directories is not None:
            directories.add(relative)
        files = set()
        models = {}
        with os.scandir(here) as entries:
            for entry in entries:
                name = entry.name
                if entry.is_dir(follow_symlinks=False):
                    child = here / name
                    if name.lower() != "loracombine" and child.resolve() == child:
                        pending.append((child, prefix + name))
                elif entry.is_file(follow_symlinks=False):
                    if name.endswith(".safetensors"):
                        info = entry.stat(follow_symlinks=False)
                        if not S_ISREG(info.st_mode):
                            continue
                        models[name] = info
                    elif (
                        not name.endswith(".json")
                        and "." + name.rpartition(".")[2].lower() not in IMAGES
                    ):
                        continue
                    files.add(name)
        previews = images(files)
        for name, stat in models.items():
            path = here / name
            rel = prefix + name
            signature = (stat.st_mtime_ns, stat.st_size)
            old = cache.pop(rel, None)
            changed = not old or old[2:4] != signature or force
            side_name = path.stem + ".json"
            side = here / side_name if side_name in files else None
            jobs.append(
                ScanJob(
                    path, rel, stat, side, old, changed, previews.get(path.stem, [])
                )
            )

    for job, item, raw, body in prepare_all(jobs):
        old = job.old
        if job.changed or old[4] != raw or old[6] != body:
            if old:
                db.execute("DELETE FROM search WHERE rowid=?", (old[0],))
            row = db.execute(
                "INSERT OR REPLACE INTO assets VALUES (?,?,?,?,?,?)",
                (
                    job.rel,
                    job.stat.st_mtime_ns,
                    job.stat.st_size,
                    raw,
                    item["header_hash"],
                    body,
                ),
            ).lastrowid
            db.execute("INSERT INTO search(rowid,body) VALUES (?,?)", (row, body))

        item["global_clicks"] = counts["global"].get(job.path.name, 0)
        item["search_clicks"] = hits.get(job.path.name, 0)
        results[job.rel] = item
    for row in cache.values():
        db.execute("DELETE FROM search WHERE rowid=?", (row[0],))
        db.execute("DELETE FROM assets WHERE rowid=?", (row[0],))
    return query(db, root, args, folder, results)


def query(db, root, args, folder, results):
    for word in args.get("q", "").casefold().split():
        if len(word) >= 3:
            rows = db.execute(
                "SELECT path FROM assets JOIN search ON assets.rowid=search.rowid WHERE search MATCH ?",
                ('"' + word.replace('"', '""') + '"',),
            )
        else:
            rows = db.execute("SELECT path FROM assets WHERE instr(body,?)", (word,))
        results = {rel: results[rel] for (rel,) in rows if rel in results}
    if args.get("folder"):
        directory(root, args["folder"])
    folder = args.get("folder", folder) if folder is None else folder

    def matches(x):
        return (
            (folder is None or x["relative_path"] == folder.strip("/"))
            and (
                not args.get("base_model")
                or x["metadata"]["base_model"] == args["base_model"]
            )
            and all(
                k not in args or bool(v) == (args[k] in ("true", "1"))
                for k, v in [
                    ("has_preview", x["has_preview"]),
                    ("has_trigger", has_trigger(x["config"].get("activation_text"))),
                ]
            )
        )

    key = {
        "name": "name",
        "size": "file_size",
        "mtime": "mtime_ns",
        "clicks": "global_clicks",
    }.get(args.get("sort", "name"))
    if not key:
        raise BadRequest("Invalid sort")
    items = sorted(filter(matches, results.values()), key=lambda x: x["rel_path"])
    return sorted(
        items,
        key=lambda x: x[key],
        reverse=args.get("order", "asc" if key == "name" else "desc") == "desc",
    )


def has_text(value):
    values = value if isinstance(value, list) else [value]
    return any(isinstance(v, str) and v.strip() for v in values)


def has_trigger(value):
    # Arrays already contain individual tokens. For legacy text, even the
    # escape or grouping characters themselves count as non-separators.
    if isinstance(value, list):
        return has_text(value)
    return isinstance(value, str) and bool(re.search(r"[^\s,，]", value))


def health(items):
    groups = defaultdict(list)
    for item in items:
        if item["header_hash"]:
            groups[item["file_size"], item["header_hash"]].append(item["rel_path"])
    return {
        "base_models": Counter(x["metadata"]["base_model"] for x in items),
        "missing_preview": [x["rel_path"] for x in items if not x["has_preview"]],
        "missing_trigger": [
            x["rel_path"]
            for x in items
            if not has_trigger(x["config"].get("activation_text"))
        ],
        "missing_note": [
            x["rel_path"] for x in items if not has_text(x["config"].get("notes"))
        ],
        "duplicates": [group for group in groups.values() if len(group) > 1],
    }
