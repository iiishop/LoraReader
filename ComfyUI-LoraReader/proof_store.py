"""Local output references, immutable takes, and explicit preferences."""

import json
import re
import secrets
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import UTC, datetime
from pathlib import Path
from threading import Lock

if __package__:
    from .identity import digest, relative
else:
    from identity import digest, relative


def sha(value):
    if not isinstance(value, str) or not re.fullmatch("[0-9a-f]{64}", value):
        raise ValueError("需要完整 SHA256")
    return value


def output(root, name):
    path = (root / relative(name)).resolve()
    if not path.is_relative_to(root.resolve()) or path.suffix.lower() != ".png":
        raise ValueError("请使用输出目录内的 PNG 相对路径")
    return path


class Archive:
    def __init__(self, folder):
        folder.mkdir(parents=True, exist_ok=True)
        self.file = folder / "proof.sqlite3"
        with self.connection() as db:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS proof(
              id TEXT PRIMARY KEY, record TEXT NOT NULL, path TEXT NOT NULL,
              image TEXT UNIQUE NOT NULL, favorite INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS used(
              model TEXT, proof TEXT, PRIMARY KEY(model, proof));
            CREATE TABLE IF NOT EXISTS weight(
              lora_sha256 TEXT, ckpt_sha256 TEXT, engine TEXT,
              m REAL, c REAL, proof_id TEXT, saved_at TEXT,
              PRIMARY KEY(lora_sha256,ckpt_sha256,engine));
            CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value INTEGER);
            """)

    @contextmanager
    def connection(self):
        with closing(sqlite3.connect(self.file)) as db, db:
            db.row_factory = sqlite3.Row
            yield db

    def enabled(self, value=None):
        with self.connection() as db:
            if type(value) is bool:
                db.execute("REPLACE INTO settings VALUES('history',?)", (value,))
            row = db.execute(
                "SELECT value FROM settings WHERE key='history'"
            ).fetchone()
            return row is None or bool(row[0])

    def add(self, record, name, image):
        with self.connection() as db:
            key = record["proof_id"]
            if not db.execute(
                "INSERT INTO proof(id,record,path,image) VALUES(?,?,?,?) ON CONFLICT(image) DO NOTHING",
                (key, json.dumps(record, allow_nan=False), relative(name), sha(image)),
            ).rowcount:
                return
            if record["scope"] == "verified":
                db.executemany(
                    "INSERT INTO used VALUES(?,?)",
                    [
                        (sha(row["sha256"]), key)
                        for row in record["applied_rows"]
                        if row["effective_m"] or row["effective_c"]
                    ],
                )

    def history(self, model, partner=None, favorites=False, offset=0):
        args = [sha(model)]
        query = "SELECT p.* FROM used u JOIN proof p ON p.id=u.proof WHERE u.model=?"
        if partner:
            query += " AND p.id IN (SELECT proof FROM used WHERE model=?)"
            args.append(sha(partner))
        if favorites:
            query += " AND p.favorite=1"
        with self.connection() as db:
            return [
                dict(
                    json.loads(r["record"]),
                    favorite=bool(r["favorite"]),
                    image_sha256=r["image"],
                    path=r["path"],
                )
                for r in db.execute(
                    query + " ORDER BY p.rowid DESC LIMIT 50 OFFSET ?",
                    (*args, max(0, int(offset))),
                )
            ]

    def get(self, key):
        with self.connection() as db:
            row = db.execute("SELECT * FROM proof WHERE id=?", (key,)).fetchone()
            if not row:
                raise ValueError("未找到留片")
            return row

    def favorite(self, key, value):
        with self.connection() as db:
            if (
                type(value) is not bool
                or not db.execute(
                    "UPDATE proof SET favorite=? WHERE id=?", (value, key)
                ).rowcount
            ):
                raise ValueError("收藏标记无效")

    def rebind(self, key, root, name):
        if digest(output(root, name), force=True) != self.get(key)["image"]:
            raise ValueError("图片内容与原成片不同")
        with self.connection() as db:
            db.execute("UPDATE proof SET path=? WHERE id=?", (name, key))

    def remember(self, key, model):
        data = json.loads(self.get(key)["record"])
        row = next((r for r in data["applied_rows"] if r["sha256"] == sha(model)), None)
        if (
            data["scope"] != "verified"
            or not row
            or row.get("schedule_active")
            or not (row["effective_m"] or row["effective_c"])
        ):
            raise ValueError("无法确认恒定权重")
        with self.connection() as db:
            db.execute(
                "REPLACE INTO weight VALUES(?,?,?,?,?,?,?)",
                (
                    model,
                    sha(data.get("ckpt_sha256")),
                    data["engine"],
                    row["effective_m"],
                    row["effective_c"],
                    key,
                    datetime.now(UTC).isoformat(),
                ),
            )

    def weights(self, model, base, engine):
        with self.connection() as db:
            return [
                dict(r)
                for r in db.execute(
                    "SELECT * FROM weight WHERE lora_sha256=? AND engine=? AND (? IS NULL OR ckpt_sha256=?) ORDER BY saved_at DESC",
                    (sha(model), engine, sha(base) if base else None, base),
                )
            ]


# Capabilities are never persisted or reconstructed from uploaded metadata.
_handles = {}
_lock = Lock()


def issue(record, path, image):
    now = time.monotonic()
    with _lock:
        while _handles:
            oldest = next(iter(_handles))
            if len(_handles) < 256 and _handles[oldest][0] > now:
                break
            del _handles[oldest]
        token = secrets.token_urlsafe(32)
        _handles[token] = (now + 1800, json.dumps(record), path, image)
        return token


def resolve_proof(handle):
    """For explicit collection only. Return frozen take, validated file and digest."""
    with _lock:
        expires, record, path, image = _handles.get(handle, (0, None, None, None))
        if time.monotonic() >= expires:
            _handles.pop(handle, None)
            raise ValueError("留片凭据已失效")
    if digest(path, force=True) != image:
        raise ValueError("原图已变化")
    return json.loads(record), Path(path), image
