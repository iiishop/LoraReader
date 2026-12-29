"""Read-only loopback transport. Never dereference Reader sidecar URLs."""

import asyncio
import json
import re
from collections import Counter
from http.client import HTTPConnection, HTTPException
from pathlib import Path
from threading import RLock
from urllib.parse import parse_qs, urlencode
from uuid import uuid4

from . import security
from .identity import Registry, relative
from .portable_recipe import validate, verify


class Changed(Exception):
    pass


class Offline(Exception):
    pass


def read(action, bound_id=None, **query):
    library_id = bound_id
    fields = {
        "config": set(),
        "scan-all-loras": set(),
        "previews": {"path", "name"},
        "preview": {"path", "file", "image_id", "library_id"},
        "lora-combinations": set(),
    }
    if fields.get(action) != query.keys() or (action != "config" and not library_id):
        raise ValueError("无效读取动作")
    conn = HTTPConnection("127.0.0.1", 5000, timeout=15)
    try:
        headers = {"X-Library-Id": library_id} if library_id else {}
        conn.request("GET", "/api/" + action + "?" + urlencode(query), headers=headers)
        response = conn.getresponse()
        if response.status == 409:
            raise Changed
        if response.status != 200:
            raise Offline
        limit = 64 * 1024 * 1024
        data = response.read(limit + 1)
        if len(data) > limit:
            raise Offline
        if action == "preview":
            mime = response.getheader("Content-Type", "").split(";")[0]
            if mime not in {
                "image/png",
                "image/webp",
                "image/jpeg",
                "image/gif",
                "image/avif",
            }:
                raise Offline
            return data, mime
        return json.loads(data)
    except (OSError, HTTPException, ValueError) as exc:
        raise Offline from exc
    finally:
        conn.close()


def cover(url, folder, items):
    if not isinstance(url, str) or not url.startswith("/preview?"):
        return None
    query = url.split("?", 1)[1]
    versions = [
        parse_qs(q, keep_blank_values=True) for q in (query, query.replace("+", "%2B"))
    ]
    matches = [
        item
        for item in items
        if any(q.get("path", [""]) == [folder] for q in versions)
        and any(q.get("file") == [item["filename"]] for q in versions)
    ]
    return matches[0] if len(matches) == 1 else None


class Bridge:
    def __init__(self):
        self.lock = RLock()
        self.current = None
        self.tokens = set()

    def config(self):
        config = read("config")
        lid = config.get("library_id")
        if not isinstance(lid, str) or not re.fullmatch("[a-zA-Z0-9_-]{1,128}", lid):
            raise Offline
        root = Path(config["lora_path"])
        if not root.is_absolute():
            raise Offline
        return lid, root

    def status(self, refresh=False):
        with self.lock:
            key = self.config()
            lid, root = key
            if self.current != key or refresh:
                self.current = None
                self.tokens.clear()
                data = read("scan-all-loras", lid)
                if data["library_id"] != lid:
                    raise Changed
                self.records = data["lora_files"]
                self.current = key
            # Keep the Reader scan, never a stale resolution of Comfy root precedence.
            rows = Registry.current().catalog(root, self.records)
            if self.config() != key:
                raise Changed
            self.resources = {r["rel_path"]: r for r in rows if r["rel_path"]}
            counts = Counter(r["status"] for r in rows)
            return {
                "library_id": lid,
                "library": root.name,
                "counts": {
                    k: counts[k]
                    for k in (
                        "matched",
                        "reader_only",
                        "comfy_only",
                        "ambiguous",
                        "shadowed",
                    )
                },
            }

    def check(self, lid, token):
        key = self.config()
        with self.lock:
            if key != self.current or key[0] != lid or token not in self.tokens:
                raise Changed

    def live_catalog(self, registry, lid, token):
        with self.lock:
            self.check(lid, token)
            root = self.current[1]
            records = self.records
        return registry.catalog(root, records)

    def check_rows(self, registry, lid, token, snapshot):
        if snapshot.get("library_ref") != lid:
            raise Changed
        matched = {
            item["rel_path"]: item["name"]
            for item in self.live_catalog(registry, lid, token)
            if item["status"] == "matched"
        }
        unavailable = set()
        for row in snapshot["rows"]:
            rel = row.get("reader_rel_path")
            if rel and matched.get(rel) != registry.execution_name(row["name"]):
                if row.get("enabled") is not False:
                    raise Changed
                # A disabled reference is history. A lower-priority root may
                # now resolve the exact same execution name to another file.
                unavailable.add(row["row_id"])
        return unavailable

    def request(self, action, lid, token, data):
        allowed = {
            "status": {"refresh"},
            "bind": {"library_id", "confirm"},
            "catalog": set(),
            "recipes": set(),
            "disconnect": set(),
            "previews": {"rel_path", "cover"},
            "image": {"rel_path", "file", "image_id", "library_id"},
        }
        if action not in allowed or data.keys() - allowed[action]:
            raise ValueError("不支持的读取参数")
        if action == "image" and data.get("library_id") != lid:
            raise Changed
        if action == "status":
            return self.status(data.get("refresh") == "1")
        if action == "bind":
            with self.lock:
                if (
                    data.get("confirm") is not True
                    or data.get("library_id") != lid
                    or self.current != self.config()
                    or self.current[0] != lid
                ):
                    raise Changed
                session = uuid4().hex
                self.tokens.add(session)
                return {"session": session, "library_id": lid}
        if action == "disconnect":
            with self.lock:
                self.tokens.discard(token)
            return {"connected": False}
        if action == "catalog":
            self.check(lid, token)
            items = self.live_catalog(Registry.current(), lid, token)
            self.check(lid, token)
            return {"library_id": lid, "items": items}
        self.check(lid, token)
        if action == "recipes":
            result = {"library_id": lid, "recipes": read("lora-combinations", lid)}
        else:
            result = self.preview(action, lid, data)
        self.check(lid, token)
        return result

    def preview(self, action, lid, data):
        rel = relative(data["rel_path"])
        if rel not in self.resources:
            raise ValueError("资源不在当前库")
        folder, _, name = rel.rpartition("/")
        snapshot = read(
            "previews", lid, path=folder, name=name.removesuffix(".safetensors")
        )
        if snapshot["library_id"] != lid or snapshot["rel_path"] != rel:
            raise Changed
        items = [
            {"filename": relative(i["filename"]), "image_id": i["image_id"]}
            for i in snapshot["items"]
            if "/" not in i["filename"]
        ]
        if action == "previews":
            selected = cover(data.get("cover"), folder, items)
            return {
                "library_id": lid,
                "rel_path": rel,
                "items": items,
                "config": snapshot["config"],
                "cover": selected,
                "ambiguous": "cover" in data and selected is None,
            }
        for item in items:
            if (
                item["filename"] == data["file"]
                and item["image_id"] == data["image_id"]
            ):
                return read(
                    "preview",
                    lid,
                    path=folder,
                    file=item["filename"],
                    image_id=item["image_id"],
                    library_id=lid,
                )
        raise Changed


bridge = Bridge()


def portable(path, data, lid=None, token=None):
    if data.keys() - {"snapshot", "choices", "propose", "force", "locate", "legacy"}:
        raise ValueError("不支持的配方参数")
    snapshot = data["snapshot"]
    if path.endswith("/export"):
        if snapshot.get("schema_version") == 1:
            validate(snapshot)
        return snapshot
    registry = Registry.current()
    bound = lid is not None or token is not None
    unavailable = (
        bridge.check_rows(registry, lid, token, snapshot) if bound else frozenset()
    )
    result = verify(
        snapshot,
        registry,
        reader_bound=bound,
        unavailable=unavailable,
        choices=data.get("choices"),
        propose=data.get("propose"),
        force=data.get("force") is True,
        locate=data.get("locate") is True,
        old_format=data.get("legacy") is True,
    )
    if bound:
        bridge.check_rows(Registry.current(), lid, token, snapshot)
        bridge.check(lid, token)
    return result


def register_routes(routes):
    from server import PromptServer

    # A route table alone cannot install the namespace guard.
    app = getattr(PromptServer.instance, "app", None)
    if app is None:
        return

    from aiohttp import web
    from comfy.cli_args import args

    security.install(app, args.listen)
    prefix = "/lorareader/v1/"
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff"}

    async def handle(request):
        path = request.path.split(prefix, 1)[1]
        try:
            if request.method == "POST":
                if request.content_type != "application/json":
                    raise web.HTTPUnsupportedMediaType()
                data = await request.json()
            else:
                data = dict(request.query)
            if not isinstance(data, dict):
                raise TypeError
            lid = request.headers.get("X-Library-Id")
            token = request.headers.get("X-Reader-Session")
            if path.startswith("reader/"):
                lid = lid or data.get("library_id")
                result = await asyncio.to_thread(
                    bridge.request, path.split("/")[1], lid, token, data
                )
                if isinstance(result, tuple):
                    return web.Response(
                        body=result[0], content_type=result[1], headers=headers
                    )
            else:
                result = await asyncio.to_thread(portable, path, data, lid, token)
            return web.json_response(
                result,
                headers=headers,
                dumps=lambda obj: json.dumps(obj, allow_nan=False),
            )
        except Changed:
            return web.json_response(
                {"error": "库、会话或图片已变更，请重新连接"}, status=409
            )
        except Offline:
            return web.json_response(
                {"error": "Reader 未连接，请确认同机服务和选库"}, status=503
            )
        except (
            KeyError,
            TypeError,
            ValueError,
            AttributeError,
            OSError,
            RecursionError,
        ):
            return web.json_response(
                {"error": "无法验证配方、资源或文件版本，请检查后重试"}, status=400
            )

    for action in ("status", "catalog", "previews", "image", "recipes"):
        routes.get(prefix + "reader/" + action)(handle)
    for action in (
        "reader/bind",
        "reader/disconnect",
        "identity/verify",
        "recipes/portable/export",
        "recipes/portable/import",
    ):
        routes.post(prefix + action)(handle)
