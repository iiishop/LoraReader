"""Application-layer background scan task lifecycle for non-blocking UI responsiveness.

Indexing primitives (header parsing, sidecar loading, SQLite schema) remain owned by
``lora_reader.index``. This module manages asynchronous execution, fast cached-snapshot
reopen, progressive cold-scan publishing, deduplication, cancellation, and atomic commit.
"""

from __future__ import annotations

import hashlib
import logging
import os
import sqlite3
import threading
import time
from contextlib import closing
from dataclasses import dataclass, field
from pathlib import Path
from stat import S_ISREG
from uuid import uuid4

from . import index
from .files import images, load, save

logger = logging.getLogger(__name__)

FIRST_BATCH_SIZE = 48
BATCH_SIZE = 64
PARALLEL_BATCH_SECONDS = 0.020
PROGRESSIVE_PUBLISH_INTERVAL = 0.25
MAX_WAIT_MS = 250
MAX_RETAINED_TASKS = 16


def _library_hash(root: Path) -> str:
    return hashlib.sha256(str(root).encode()).hexdigest()


def _db_path(state: Path, root: Path) -> Path:
    return state / (_library_hash(root) + ".sqlite")


def _snapshot_path(state: Path, root: Path) -> Path:
    return state / (_library_hash(root) + ".snapshot.json")


def _cover_stamps(files: dict[str, os.stat_result], pics: list[str]) -> list[str]:
    return [
        f"{info.st_ino}:{info.st_mtime_ns}:{info.st_size}"
        for name in pics
        if (info := files.get(name)) is not None
    ]


def _sort_items(items: list[dict]) -> list[dict]:
    by_rel = sorted(items, key=lambda x: x["rel_path"])
    return sorted(by_rel, key=lambda x: x["name"])


def _apply_clicks(items: list[dict], state: Path) -> list[dict]:
    counts = index.clicks(state)
    global_counts = counts["global"]
    for item in items:
        item["global_clicks"] = global_counts.get(item["name"], 0)
        item["search_clicks"] = 0
    return items


def load_snapshot(root: Path, state: Path) -> tuple[list[dict], list[str]] | None:
    path = _snapshot_path(state, root)
    if not path.is_file():
        return None
    try:
        data = load(path)
    except (ValueError, OSError):
        return None
    if (
        not isinstance(data, dict)
        or data.get("version") != 1
        or data.get("root") != str(root)
        or not isinstance(data.get("lora_files"), list)
        or not isinstance(data.get("directories"), list)
    ):
        return None
    items = [dict(item) for item in data["lora_files"] if isinstance(item, dict)]
    dirs = [d for d in data["directories"] if isinstance(d, str)]
    _apply_clicks(items, state)
    return items, dirs


def save_snapshot(
    root: Path, state: Path, items: list[dict], directories: list[str]
) -> None:
    save(
        _snapshot_path(state, root),
        {
            "version": 1,
            "root": str(root),
            "directories": directories,
            "lora_files": items,
        },
        compact=True,
    )


def _read_sqlite_cache(db_path: Path) -> dict[str, tuple]:
    if not db_path.is_file():
        return {}
    for attempt in range(2):
        try:
            with closing(sqlite3.connect(db_path, timeout=5.0)) as db:
                row = db.execute(
                    "SELECT name FROM sqlite_master WHERE type='table' AND name='assets'"
                ).fetchone()
                if not row:
                    return {}
                return {r[1]: r for r in db.execute("SELECT rowid,* FROM assets")}
        except sqlite3.DatabaseError as exc:
            if attempt or getattr(exc, "sqlite_errorcode", None) not in (
                sqlite3.SQLITE_CORRUPT,
                sqlite3.SQLITE_NOTADB,
            ):
                raise
            db_path.unlink(missing_ok=True)
            return {}
    return {}


def _commit_sqlite(
    db_path: Path, prepared_by_rel: dict[str, tuple[index.ScanJob, dict, str, str]]
) -> None:
    for attempt in range(2):
        try:
            with closing(sqlite3.connect(db_path, timeout=5.0)) as db, db:
                db.execute(
                    "CREATE TABLE IF NOT EXISTS assets(path TEXT PRIMARY KEY,mtime INTEGER,size INTEGER,meta TEXT,digest TEXT,body TEXT)"
                )
                db.execute(
                    'CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(body, tokenize="trigram")'
                )
                existing = {r[1]: r for r in db.execute("SELECT rowid,* FROM assets")}
                for rel, (job, item, raw, body) in prepared_by_rel.items():
                    old = existing.pop(rel, None)
                    sig = (job.stat.st_mtime_ns, job.stat.st_size)
                    if (
                        not old
                        or old[2:4] != sig
                        or old[4] != raw
                        or old[6] != body
                        or job.changed
                    ):
                        if old:
                            db.execute("DELETE FROM search WHERE rowid=?", (old[0],))
                        row = db.execute(
                            "INSERT OR REPLACE INTO assets VALUES (?,?,?,?,?,?)",
                            (
                                rel,
                                job.stat.st_mtime_ns,
                                job.stat.st_size,
                                raw,
                                item["header_hash"],
                                body,
                            ),
                        ).lastrowid
                        db.execute(
                            "INSERT INTO search(rowid,body) VALUES (?,?)", (row, body)
                        )
                for old in existing.values():
                    db.execute("DELETE FROM search WHERE rowid=?", (old[0],))
                    db.execute("DELETE FROM assets WHERE rowid=?", (old[0],))
                return
        except sqlite3.DatabaseError as exc:
            if attempt or getattr(exc, "sqlite_errorcode", None) not in (
                sqlite3.SQLITE_CORRUPT,
                sqlite3.SQLITE_NOTADB,
            ):
                raise
            db_path.unlink(missing_ok=True)


def _scan_single_folder(
    root: Path,
    rel_folder: str,
    cache: dict[str, tuple],
    force: bool,
    *,
    fresh_rels: set[str] | frozenset[str] = frozenset(),
) -> tuple[bool, list[tuple[index.ScanJob, list[str]]]]:
    here = root / rel_folder if rel_folder else root
    if not here.is_dir() or here.is_symlink() or here.resolve() != here:
        return False, []
    names = [entry.name for entry in here.iterdir()]
    files = {n: info for n in names if S_ISREG((info := (here / n).lstat()).st_mode)}
    previews = images(files.keys())
    out: list[tuple[index.ScanJob, list[str]]] = []
    for name, stat in files.items():
        if not name.endswith(".safetensors"):
            continue
        path = here / name
        rel = path.relative_to(root).as_posix()
        signature = (stat.st_mtime_ns, stat.st_size)
        old = cache.get(rel)
        already_fresh = rel in fresh_rels and old is not None and old[2:4] == signature
        changed = (
            False if already_fresh else (not old or old[2:4] != signature or force)
        )
        side = path.with_suffix(".json")
        if side.name not in files:
            side = None
        pics = previews.get(path.stem, [])
        out.append(
            (
                index.ScanJob(path, rel, stat, side, old, changed, pics),
                _cover_stamps(files, pics),
            )
        )
    return True, out


@dataclass
class ScanTask:
    job_id: str
    library_id: str
    root: Path
    force: bool
    status: str = "running"
    phase: str = "discovering"
    discovered: int = 0
    processed: int = 0
    total: int = 0
    ready_count: int = 0
    snapshot_version: int = 0
    has_cached: bool = False
    progressive: bool = True
    partial: bool = True
    error: str = ""
    cancel_reason: str = ""
    superseded_by: str = ""
    start_mutation_seq: int = 0
    snapshot_mutation_seq: int = 0
    completed_mutation_seq: int = -1
    snapshot_items: list[dict] = field(default_factory=list)
    snapshot_dirs: list[str] = field(default_factory=list)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    thread: threading.Thread | None = None

    def to_payload(self, *, since: int = -1) -> dict:
        data: dict = {
            "job_id": self.job_id,
            "library_id": self.library_id,
            "status": self.status,
            "phase": self.phase,
            "force": self.force,
            "discovered": self.discovered,
            "processed": self.processed,
            "total": self.total,
            "ready_count": self.ready_count,
            "snapshot_version": self.snapshot_version,
            "mutation_seq": self.snapshot_mutation_seq,
            "has_cached": self.has_cached,
            "partial": self.partial,
            "error": self.error,
        }
        if self.cancel_reason:
            data["cancel_reason"] = self.cancel_reason
        if self.superseded_by:
            data["superseded_by"] = self.superseded_by
        if self.snapshot_version > max(since, 0):
            data["lora_files"] = self.snapshot_items
            data["directories"] = self.snapshot_dirs
        return data


class ScanTaskManager:
    """Manages per-library background scan jobs without holding library.lock during I/O."""

    def __init__(self, state: Path, file_lock, read_settings):
        self._state = state
        self._file_lock = file_lock
        self._read_settings = read_settings
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._tasks: dict[str, ScanTask] = {}
        self._active_by_library: dict[str, str] = {}
        self._latest_completed_by_library: dict[str, str] = {}
        self._mutation_seq: dict[str, int] = {}
        self._snapshot_saved_seq: dict[str, int] = {}
        self._mutated_folders: dict[str, set[str | None]] = {}
        self._shutting_down = False

    def _prune(self) -> None:
        if len(self._tasks) <= MAX_RETAINED_TASKS:
            return
        keep = set(self._active_by_library.values()) | set(
            self._latest_completed_by_library.values()
        )
        for job_id in list(self._tasks):
            if len(self._tasks) <= MAX_RETAINED_TASKS:
                break
            task = self._tasks[job_id]
            if job_id not in keep and task.status != "running":
                self._tasks.pop(job_id, None)

    def mutation_seq(self, library_id: str) -> int:
        if not library_id:
            return 0
        with self._cond:
            return self._mutation_seq.get(library_id, 0)

    def note_mutation(self, library_id: str, rel_folder: str | None = None) -> int:
        if not library_id:
            return 0
        with self._cond:
            seq = self._mutation_seq.get(library_id, 0) + 1
            self._mutation_seq[library_id] = seq
            if library_id in self._active_by_library:
                self._mutated_folders.setdefault(library_id, set()).add(rel_folder)
            return seq

    def cancel_except(self, library_id: str | None = None) -> None:
        with self._cond:
            for lib, job_id in list(self._active_by_library.items()):
                if lib == library_id:
                    continue
                task = self._tasks.get(job_id)
                if task and task.status == "running":
                    task.cancel_event.set()
                    task.status = "cancelled"
                    task.phase = "cancelled"
                    task.cancel_reason = "library_changed"
                self._active_by_library.pop(lib, None)
                self._mutated_folders.pop(lib, None)
            self._cond.notify_all()

    def start(
        self,
        root: Path,
        library_id: str,
        *,
        force: bool = False,
        fresh: bool = False,
        min_mutation_seq: int | None = None,
    ) -> dict:
        with self._cond:
            if self._shutting_down:
                raise RuntimeError("Scan manager is shutting down")
            # Cancel tasks belonging to any previous library immediately.
            for lib, old_id in list(self._active_by_library.items()):
                if lib != library_id:
                    old = self._tasks.get(old_id)
                    if old and old.status == "running":
                        old.cancel_event.set()
                        old.status = "cancelled"
                        old.phase = "cancelled"
                        old.cancel_reason = "library_changed"
                    self._active_by_library.pop(lib, None)
                    self._mutated_folders.pop(lib, None)

            existing_id = self._active_by_library.get(library_id)
            existing = self._tasks.get(existing_id) if existing_id else None
            effective_force = force
            if existing and existing.status == "running":
                # Deduplicate identical read-only scans. Authoritative post-write
                # refreshes (`fresh=True`) supersede incremental scans (and any
                # scan when external disk changes are possible, i.e. no
                # `min_mutation_seq`), while allowing an in-flight force scan to
                # finish its Phase 3 folder reconciliation for confirmed API
                # mutations without emitting pre-mutation snapshots.
                can_reuse = (not force or existing.force) and (
                    not fresh or (min_mutation_seq is not None and existing.force)
                )
                if can_reuse:
                    required_seq = max(min_mutation_seq or 0, 0)
                    since = (
                        existing.snapshot_version
                        if required_seq > 0
                        and existing.snapshot_mutation_seq < required_seq
                        else -1
                    )
                    return existing.to_payload(since=since)
                effective_force = force or existing.force
                existing.cancel_event.set()
                existing.status = "cancelled"
                existing.phase = "cancelled"
                existing.cancel_reason = "superseded"

            start_seq = self._mutation_seq.get(library_id, 0)
            saved_seq = self._snapshot_saved_seq.get(library_id, 0)
            required_seq = max(min_mutation_seq or 0, 0)
            use_cached = (
                not fresh
                and saved_seq >= required_seq
                and (start_seq == 0 or saved_seq >= start_seq)
            )
            cached = load_snapshot(root, self._state) if use_cached else None
            job_id = uuid4().hex
            progressive = (not fresh) and (cached is None)
            task = ScanTask(
                job_id=job_id,
                library_id=library_id,
                root=root,
                force=effective_force,
                progressive=progressive,
                partial=progressive,
                start_mutation_seq=start_seq,
                snapshot_mutation_seq=start_seq,
            )
            if cached is not None:
                items, dirs = cached
                task.has_cached = True
                task.progressive = False
                task.partial = False
                task.snapshot_items = items
                task.snapshot_dirs = dirs
                task.ready_count = len(items)
                task.snapshot_mutation_seq = saved_seq
                task.snapshot_version = 1
            if existing and existing.status == "cancelled":
                existing.superseded_by = job_id

            self._tasks[job_id] = task
            self._active_by_library[library_id] = job_id
            self._mutated_folders[library_id] = set()
            self._prune()
            worker = threading.Thread(
                target=self._run,
                args=(task,),
                name=f"scan-{job_id[:8]}",
                daemon=True,
            )
            task.thread = worker
            payload = task.to_payload(since=-1)
            self._cond.notify_all()
            worker.start()
            return payload

    def status(
        self,
        job_id: str,
        library_id: str,
        *,
        since: int = -1,
        wait_ms: int = 0,
    ) -> dict | None:
        timeout = min(max(wait_ms, 0), MAX_WAIT_MS) / 1000.0
        with self._cond:
            task = self._tasks.get(job_id)
            if not task or task.library_id != library_id:
                return None
            # Wake immediately for usable data or terminal state. Sample counters
            # at the caller's bounded timeout instead of a request per folder/batch.
            if timeout > 0:
                self._cond.wait_for(
                    lambda: (
                        task.status != "running"
                        or task.snapshot_version > max(since, 0)
                        or self._shutting_down
                    ),
                    timeout,
                )
            return task.to_payload(since=since)

    def cancel(self, job_id: str, library_id: str) -> dict | None:
        with self._cond:
            task = self._tasks.get(job_id)
            if not task or task.library_id != library_id:
                return None
            if task.status == "running":
                task.cancel_event.set()
                task.status = "cancelled"
                task.phase = "cancelled"
                task.cancel_reason = "cancelled"
                if self._active_by_library.get(library_id) == job_id:
                    self._active_by_library.pop(library_id, None)
                    self._mutated_folders.pop(library_id, None)
                self._cond.notify_all()
            return task.to_payload(since=task.snapshot_version)

    def available_items(
        self,
        library_id: str,
        *,
        job_id: str | None = None,
        allow_active: bool = True,
    ) -> list[dict] | None:
        with self._cond:
            if job_id:
                task = self._tasks.get(job_id)
                if (
                    task
                    and task.library_id == library_id
                    and task.status == "completed"
                    and task.completed_mutation_seq
                    == self._mutation_seq.get(library_id, 0)
                ):
                    return [dict(item) for item in task.snapshot_items]
                return None
            if not allow_active:
                return None
            active_id = self._active_by_library.get(library_id)
            if not active_id:
                return None
            task = self._tasks.get(active_id)
            if task and task.status == "running":
                return [dict(item) for item in task.snapshot_items]
            return None

    def shutdown(self, timeout: float = 3.0) -> None:
        threads: list[threading.Thread] = []
        with self._cond:
            self._shutting_down = True
            for task in self._tasks.values():
                if task.status == "running":
                    task.cancel_event.set()
                    task.status = "cancelled"
                    task.phase = "cancelled"
                    task.cancel_reason = "shutdown"
                if task.thread and task.thread.is_alive():
                    threads.append(task.thread)
            self._active_by_library.clear()
            self._mutated_folders.clear()
            self._cond.notify_all()
        deadline = time.monotonic() + timeout
        for thread in threads:
            remaining = max(0.0, deadline - time.monotonic())
            thread.join(timeout=remaining)

    def _is_concurrently_vanished(
        self, task: ScanTask, path: Path, rel_folder: str
    ) -> bool:
        """Return True iff `path` disappeared due to a confirmed concurrent mutation.

        Briefly acquires `self._file_lock` so any in-progress Flask mutation holding
        `library.lock` (e.g. `move_batch` followed by `note_mutation`) finishes
        recording its mutated folders before we check `_mutated_folders`. Real disk
        errors (broken root, PermissionError, unmutated missing files, or synthetic
        errors while the file still exists) return False and propagate unchanged.
        """
        with self._file_lock():
            if task.cancel_event.is_set():
                return False
            current = self._read_settings()
            if (
                current.get("library_id") != task.library_id
                or Path(current.get("lora_path", "")) != task.root
                or not task.root.is_dir()
            ):
                return False
            with self._cond:
                mutated_seq = self._mutation_seq.get(task.library_id, 0)
                mutated_folders = set(self._mutated_folders.get(task.library_id, set()))
            if mutated_seq == task.start_mutation_seq:
                return False
            if rel_folder not in mutated_folders and None not in mutated_folders:
                return False
            return not path.exists()

    def _run(self, task: ScanTask) -> None:
        root = task.root
        db_path = _db_path(self._state, root)
        try:
            if task.cancel_event.is_set():
                return

            # Phase 0: read existing SQLite cache under a brief lock.
            with self._file_lock():
                if task.cancel_event.is_set():
                    return
                current = self._read_settings()
                if current.get("library_id") != task.library_id:
                    self._mark_cancelled(task)
                    return
                cache = _read_sqlite_cache(db_path)

            if task.cancel_event.is_set():
                return

            # Phase 1: discover directories & models without holding library.lock.
            directories: set[str] = set()
            jobs: list[index.ScanJob] = []
            stamps_by_rel: dict[str, list[str]] = {}

            def fail(exc):
                raise exc

            discovered = 0
            for current_dir, dirs, names in os.walk(root, onerror=fail):
                if task.cancel_event.is_set():
                    return
                here = Path(current_dir)
                dirs[:] = [
                    d
                    for d in dirs
                    if d.lower() != "loracombine"
                    and not (here / d).is_symlink()
                    and (here / d).resolve() == here / d
                ]
                relative = here.relative_to(root).as_posix() if here != root else ""
                files: dict[str, os.stat_result] = {}
                for n in names:
                    try:
                        info = os.lstat(os.path.join(current_dir, n))
                    except FileNotFoundError:
                        if task.cancel_event.is_set():
                            return
                        if self._is_concurrently_vanished(task, here / n, relative):
                            continue
                        raise
                    if S_ISREG(info.st_mode):
                        files[n] = info
                previews = images(files.keys())
                directories.add(relative)
                for idx, (name, stat) in enumerate(files.items()):
                    if idx % 64 == 0 and task.cancel_event.is_set():
                        return
                    if not name.endswith(".safetensors"):
                        continue
                    path = here / name
                    rel = f"{relative}/{name}" if relative else name
                    signature = (stat.st_mtime_ns, stat.st_size)
                    old = cache.get(rel)
                    changed = not old or old[2:4] != signature or task.force
                    side = path.with_suffix(".json")
                    if side.name not in files:
                        side = None
                    pics = previews.get(path.stem, [])
                    stamps_by_rel[rel] = _cover_stamps(files, pics)
                    jobs.append(
                        index.ScanJob(path, rel, stat, side, old, changed, pics)
                    )
                    discovered += 1
                with self._cond:
                    if task.cancel_event.is_set():
                        return
                    if task.discovered != discovered:
                        task.discovered = discovered

            if task.cancel_event.is_set():
                return

            # Deterministic shallow-first ordering so root & primary folders become
            # browsable on the very first progressive batch during a cold scan.
            jobs.sort(key=lambda j: (j.rel.count("/"), j.rel))
            if task.progressive and len(jobs) > FIRST_BATCH_SIZE:
                # Reserve half the batch for the default newest-first viewport.
                # Keep shallow-first discovery for the remaining slots and tail.
                recent = sorted(jobs, key=lambda j: (-j.stat.st_mtime_ns, j.rel))[
                    : FIRST_BATCH_SIZE // 2
                ]
                promoted = {j.rel for j in recent}
                jobs = recent + [j for j in jobs if j.rel not in promoted]
            sorted_dirs = sorted(directories)
            counts = index.clicks(self._state)
            global_counts = counts["global"]

            with self._cond:
                if task.cancel_event.is_set():
                    return
                task.phase = "indexing"
                task.discovered = len(jobs)
                task.total = len(jobs)
                task.processed = 0
                if not task.has_cached and not task.snapshot_dirs:
                    task.snapshot_dirs = sorted_dirs

            # Phase 2: prepare headers & sidecars in progressive batches (lock-free).
            prepared_by_rel: dict[str, tuple[index.ScanJob, dict, str, str]] = {}
            partial_items: list[dict] = []
            cursor = 0
            last_publish = time.monotonic()
            prepare_chunk = (
                index.prepare_batch
                if task.has_cached and not task.force
                else index.prepare_all
            )

            while cursor < len(jobs):
                if task.cancel_event.is_set():
                    return
                size = FIRST_BATCH_SIZE if cursor == 0 else BATCH_SIZE
                chunk = jobs[cursor : cursor + size]
                cursor += len(chunk)

                with self._cond:
                    if task.cancel_event.is_set():
                        return
                    mutated_now = set(self._mutated_folders.get(task.library_id, set()))

                if mutated_now:
                    active_chunk = [
                        job
                        for job in chunk
                        if (
                            None not in mutated_now
                            and job.rel.rpartition("/")[0] not in mutated_now
                        )
                        or job.path.exists()
                    ]
                else:
                    active_chunk = chunk

                try:
                    started = time.monotonic()
                    prepared_chunk = prepare_chunk(active_chunk) if active_chunk else []
                    # On fast storage small batches cost more in thread handoffs
                    # than I/O. Keep two readers for slow disks and re-evaluate
                    # at every batch in case the next folder is on slower media.
                    prepare_chunk = (
                        index.prepare_all
                        if time.monotonic() - started >= PARALLEL_BATCH_SECONDS
                        else index.prepare_batch
                    )
                except FileNotFoundError:
                    if task.cancel_event.is_set():
                        return
                    prepared_chunk = []
                    for job in active_chunk:
                        if task.cancel_event.is_set():
                            return
                        try:
                            prepared_chunk.append(index.prepare(job))
                        except FileNotFoundError:
                            rel_folder = job.rel.rpartition("/")[0]
                            if self._is_concurrently_vanished(
                                task, job.path, rel_folder
                            ):
                                continue
                            raise

                for job, item, raw, body in prepared_chunk:
                    item["global_clicks"] = global_counts.get(job.path.name, 0)
                    item["search_clicks"] = 0
                    item["cover_stamps"] = stamps_by_rel.get(job.rel, [])
                    prepared_by_rel[job.rel] = (job, item, raw, body)
                    partial_items.append(item)

                if task.cancel_event.is_set():
                    return

                now = time.monotonic()
                with self._cond:
                    if task.cancel_event.is_set():
                        return
                    task.processed = min(cursor, len(jobs))
                    should_publish = (
                        task.progressive
                        and cursor < len(jobs)
                        and len(partial_items) > 0
                        and (
                            task.snapshot_version == 0
                            or now - last_publish >= PROGRESSIVE_PUBLISH_INTERVAL
                        )
                    )
                    if should_publish:
                        task.snapshot_items = _sort_items(partial_items)
                        task.snapshot_dirs = sorted_dirs
                        task.ready_count = len(partial_items)
                        task.partial = True
                        task.snapshot_mutation_seq = task.start_mutation_seq
                        task.snapshot_version += 1
                        last_publish = now
                        self._cond.notify_all()

            if task.cancel_event.is_set():
                return

            with self._cond:
                if task.cancel_event.is_set():
                    return
                task.phase = "finalizing"

            # Phase 3: atomic commit under brief library.lock with mutation reconciliation.
            with self._file_lock():
                if task.cancel_event.is_set():
                    return
                current = self._read_settings()
                if (
                    current.get("library_id") != task.library_id
                    or Path(current.get("lora_path", "")) != root
                ):
                    self._mark_cancelled(task)
                    return

                with self._cond:
                    mutated_seq = self._mutation_seq.get(task.library_id, 0)
                    mutated_folders = set(
                        self._mutated_folders.get(task.library_id, set())
                    )

                if mutated_seq != task.start_mutation_seq:
                    if None in mutated_folders:
                        # Fallback: unknown folder scope, re-read all existing folders.
                        mutated_folders = set(directories)
                    live_cache = _read_sqlite_cache(db_path)
                    prior_by_rel = dict(prepared_by_rel)
                    reconcile_cache = dict(live_cache)
                    for rel_key, (pjob, pitem, praw, pbody) in prior_by_rel.items():
                        reconcile_cache[rel_key] = (
                            0,
                            rel_key,
                            pjob.stat.st_mtime_ns,
                            pjob.stat.st_size,
                            praw,
                            pitem["header_hash"],
                            pbody,
                        )
                    fresh_rels = set(prior_by_rel)
                    for rel_folder in sorted(
                        f for f in mutated_folders if f is not None
                    ):
                        # Remove stale entries for this folder before re-preparing.
                        for rel_key in [
                            k
                            for k, (_, item, _, _) in prepared_by_rel.items()
                            if item["relative_path"] == rel_folder
                        ]:
                            prepared_by_rel.pop(rel_key, None)
                        exists, refreshed = _scan_single_folder(
                            root,
                            rel_folder,
                            reconcile_cache,
                            force=task.force,
                            fresh_rels=fresh_rels,
                        )
                        if exists:
                            directories.add(rel_folder)
                            for job, stamps in refreshed:
                                _, item, raw, body = index.prepare(job)
                                item["cover_stamps"] = stamps
                                prepared_by_rel[job.rel] = (job, item, raw, body)
                        else:
                            directories.discard(rel_folder)
                    sorted_dirs = sorted(directories)

                final_items = _sort_items(
                    [item for _, item, _, _ in prepared_by_rel.values()]
                )
                _apply_clicks(final_items, self._state)
                _commit_sqlite(db_path, prepared_by_rel)
                save_snapshot(root, self._state, final_items, sorted_dirs)

                with self._cond:
                    if task.cancel_event.is_set():
                        return
                    commit_seq = self._mutation_seq.get(task.library_id, 0)
                    task.snapshot_items = final_items
                    task.snapshot_dirs = sorted_dirs
                    task.discovered = len(final_items)
                    task.total = len(final_items)
                    task.processed = len(final_items)
                    task.ready_count = len(final_items)
                    task.partial = False
                    task.status = "completed"
                    task.phase = "done"
                    task.snapshot_mutation_seq = commit_seq
                    task.completed_mutation_seq = commit_seq
                    self._snapshot_saved_seq[task.library_id] = commit_seq
                    task.snapshot_version += 1
                    if self._active_by_library.get(task.library_id) == task.job_id:
                        self._active_by_library.pop(task.library_id, None)
                        self._mutated_folders.pop(task.library_id, None)
                    self._latest_completed_by_library[task.library_id] = task.job_id
                    self._prune()
                    self._cond.notify_all()
        except Exception as exc:
            if task.cancel_event.is_set():
                return
            logger.exception("Background scan failed for library %s", task.library_id)
            err_msg = (
                "File operation failed. Check permissions and pending journal."
                if isinstance(exc, OSError)
                else "Scan failed"
            )
            with self._cond:
                if task.cancel_event.is_set():
                    return
                task.status = "failed"
                task.phase = "error"
                task.error = err_msg
                if self._active_by_library.get(task.library_id) == task.job_id:
                    self._active_by_library.pop(task.library_id, None)
                    self._mutated_folders.pop(task.library_id, None)
                self._cond.notify_all()

    def _mark_cancelled(self, task: ScanTask, reason: str = "library_changed") -> None:
        with self._cond:
            task.cancel_event.set()
            task.status = "cancelled"
            task.phase = "cancelled"
            if not task.cancel_reason:
                task.cancel_reason = reason
            if self._active_by_library.get(task.library_id) == task.job_id:
                self._active_by_library.pop(task.library_id, None)
                self._mutated_folders.pop(task.library_id, None)
            self._cond.notify_all()
