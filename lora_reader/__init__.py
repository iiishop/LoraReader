"""Local same-origin API used by the bundled Vue client."""

import hashlib
import json
import subprocess
import sys
import threading
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from urllib.parse import quote
from uuid import uuid4

from filelock import FileLock, Timeout
from flask import Flask, g, request, send_file
from PIL import Image, UnidentifiedImageError
from werkzeug.exceptions import (
    BadRequest,
    Conflict,
    Forbidden,
    HTTPException,
    NotFound,
    UnprocessableEntity,
)
from werkzeug.middleware.dispatcher import DispatcherMiddleware

from . import costumes, index, png_info, recipes
from .files import (
    ALIASES,
    IMAGES,
    directory,
    images,
    inside,
    leaf,
    load,
    model_path,
    move_batch,
    preview_url,
    safe_names,
    save,
)
from .files import recover as recover_moves
from .safetensors_meta import MODELS
from .scan_tasks import ScanTaskManager

PROJECT = Path(__file__).resolve().parent.parent


def payload():
    data = request.get_json()
    if not isinstance(data, dict):
        raise BadRequest()
    return data


def picture(folder, name):
    path = inside(folder, leaf(name))
    if path.suffix.lower() not in IMAGES:
        raise Forbidden()
    if not path.is_file():
        raise NotFound()
    return path


def image_id(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def recover(root, state):
    # Delete the confirmed image before replaying the sidecar updates. A crash
    # between those operations leaves the same journal for the next request.
    journal = state / "pending.json"
    if not journal.exists():
        return
    plan = load(journal)
    if "delete_preview" in plan:
        if plan["root"] != str(root):
            raise Conflict("Pending operation on another library")
        path = inside(root, plan["delete_preview"])
        if path.exists():
            if path.suffix.lower() not in IMAGES or image_id(path) != plan["image_id"]:
                raise Conflict("Pending preview deletion conflict")
            path.unlink()
    recover_moves(root, state)


def preview_snapshot(model, pics):
    """Bind confirmations to the ordered gallery under the library lock."""
    rel = model.relative_to(g.root).as_posix()
    folder = rel.rpartition("/")[0]
    versions = []
    items = []
    for name in pics:
        path = picture(model.parent, name)
        stat = path.stat()
        digest = image_id(path)
        versions.append((name, stat.st_ino, stat.st_mtime_ns, stat.st_ctime_ns, digest))
        items.append(
            {
                "filename": name,
                "image_id": digest,
                "url": preview_url(folder, name) + "&image_id=" + digest,
            }
        )
    revision = json.dumps([str(g.root), g.library_id, rel, versions]).encode()
    base = hashlib.sha256(revision)
    for item in items:
        token = base.copy()
        token.update(item["filename"].encode())
        item["confirmation"] = token.hexdigest()
    return {
        "library_id": g.library_id,
        "rel_path": rel,
        "items": items,
        "previews": [preview_url(folder, n) for n in pics],
    }


def upload(folder, base, reserved=(), *, cover=None):
    file = request.files["file"]
    try:
        with Image.open(file.stream, formats=["PNG", "WEBP"]) as image:
            ext = "." + image.format.lower()
            image.verify()
        file.stream.seek(0)
    except (
        UnidentifiedImageError,
        OSError,
        Image.DecompressionBombError,
        SyntaxError,
        ValueError,
    ):
        raise BadRequest("Invalid image")
    reserved_ci = {name.casefold() for name in reserved}
    # The first image in images() is the cover. Never fill a hole before it,
    # even when a numbered image became the cover after a deletion.
    n = 0
    if cover:
        stem = Path(cover).stem
        n = 1 if stem == base else int(stem.rsplit("_", 1)[1]) + 1
    while True:
        name = base + (f"_{n}" if n else "")
        suffixes = IMAGES | {".safetensors"} if n else IMAGES
        if not any(
            (name + suffix).casefold() in reserved_ci
            or inside(folder, name + suffix).exists()
            for suffix in suffixes
        ):
            break
        n += 1
    path = inside(folder, name + ext)
    with path.open("xb") as out:
        file.save(out)
    return path.name


def create_app(state=None):
    state = Path(state or Path.home() / ".lorareader").resolve()
    state.mkdir(parents=True, exist_ok=True)
    config = state / "config.json"
    legacy = PROJECT / "backend" / "clicks.json"
    if (
        state == Path.home() / ".lorareader"
        and not (state / "clicks.json").exists()
        and legacy.is_file()
        and not legacy.is_symlink()
    ):
        save(state / "clicks.json", load(legacy))
    app = Flask(__name__, static_folder=str(PROJECT / "LoraReader" / "dist" / "assets"))
    app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {"/api": app.wsgi_app})
    app.config.update(
        MAX_CONTENT_LENGTH=64 * 1024 * 1024, TRUSTED_HOSTS=["127.0.0.1", "localhost"]
    )
    file_lock = FileLock(state / "library.lock", timeout=15)
    local_lock = threading.RLock()

    @contextmanager
    def lock():
        # Wake the next preview/scan thread on release, without making every
        # local contender poll the filesystem at FileLock's 50 ms interval.
        deadline = time.monotonic() + file_lock.timeout
        if not local_lock.acquire(timeout=file_lock.timeout):
            raise Timeout(file_lock.lock_file)
        try:
            with file_lock.acquire(timeout=max(0, deadline - time.monotonic())):
                yield
        finally:
            local_lock.release()

    def settings():
        data = load(config, {"lora_path": ""})
        # Old configs have no selection ID. Keep reads side-effect free.
        if data.get("lora_path") and "library_id" not in data:
            data["library_id"] = hashlib.sha256(data["lora_path"].encode()).hexdigest()
        return data

    scan_manager = ScanTaskManager(state, lock, settings)
    app.extensions["scan_manager"] = scan_manager

    def record_mutation(rel_folder: str | None = None) -> int:
        seq = scan_manager.note_mutation(g.library_id, rel_folder)
        g.mutation_seq = seq
        return seq

    @app.after_request
    def attach_mutation_seq(response):
        seq = getattr(g, "mutation_seq", None)
        if seq is not None:
            response.headers["X-Mutation-Seq"] = str(seq)
        return response

    @app.before_request
    def prepare():
        if request.headers.get(
            "Origin", request.host_url.rstrip("/")
        ) != request.host_url.rstrip("/"):
            raise Forbidden()
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            raise Forbidden()
        if request.endpoint in (
            "static",
            "home",
            "icon",
            "select",
            "models",
            "scan_task_status",
            None,
        ):
            return
        g.library_guard = ExitStack()
        g.library_guard.enter_context(lock())
        if request.endpoint == "configuration":
            return
        current = settings()
        base = current.get("lora_path")
        g.library_id = current.get("library_id")
        expected = request.headers.get("X-Library-Id", request.args.get("library_id"))
        if (
            request.endpoint in ("combos", "combo_image")
            and request.method not in ("GET", "HEAD", "OPTIONS")
            and request.script_root == "/api"
            and not expected
        ):
            raise Conflict("Library changed")
        if expected is not None and expected != g.library_id:
            raise Conflict("Library changed")
        if not base:
            raise Conflict("Select a library first")
        g.root = Path(base)
        if (
            not g.root.is_absolute()
            or not g.root.is_dir()
            or g.root.resolve() != g.root
        ):
            raise NotFound("Library unavailable")
        if request.method == "HEAD":
            if (state / "pending.json").exists():
                raise Conflict("Library recovery pending")
        else:
            recover(g.root, state)

    @app.teardown_request
    def unlock(error):
        if guard := g.pop("library_guard", None):
            guard.close()

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return {"error": exc.description}, exc.code

    @app.errorhandler(Timeout)
    def busy(exc):
        return {"error": "Library busy"}, 409

    @app.errorhandler(ValueError)
    def invalid(exc):
        return {"error": "Invalid library data"}, 422

    @app.errorhandler(OSError)
    def failed(exc):
        app.logger.exception("Library operation failed")
        return {
            "error": "File operation failed. Check permissions and pending journal."
        }, 500

    @app.get("/favicon.ico")
    def icon():
        return send_file(PROJECT / "LoraReader" / "dist" / "favicon.ico")

    @app.get("/")
    def home():
        return send_file(PROJECT / "LoraReader" / "dist" / "index.html")

    @app.route("/config", methods=["GET", "POST"])
    def configuration():
        if request.method in ("GET", "HEAD"):
            return {**settings(), "desktop": bool(app.config.get("PICK_FOLDER"))}
        data = payload()
        base = data.get("lora_path")
        if not isinstance(base, str):
            raise BadRequest("Invalid library")
        # prepare() holds the library lock through save(). An empty ID
        # means no selection yet, while an omitted ID is unconditional.
        if "expected_library_id" in data:
            expected = data["expected_library_id"]
            if not isinstance(expected, str):
                raise BadRequest("Invalid library ID")
            if expected != (settings().get("library_id") or ""):
                raise Conflict("Library changed")
        if not Path(base).is_absolute() or not Path(base).is_dir():
            raise BadRequest("Invalid library")
        if (state / "pending.json").exists():
            previous = Path(load(config)["lora_path"])
            if not previous.is_dir() or previous.resolve() != previous:
                raise Conflict("Restore previous library first")
            recover(previous, state)
        previous_config = settings()
        state_id = previous_config.get("state_id")
        if not isinstance(state_id, str) or not state_id:
            state_id = uuid4().hex
        prev_seq = previous_config.get("library_seq")
        library_seq = (
            prev_seq
            if isinstance(prev_seq, int) and not isinstance(prev_seq, bool)
            else 0
        ) + 1
        library_id = uuid4().hex
        save(
            config,
            {
                "lora_path": str(Path(base).resolve()),
                "library_id": library_id,
                "library_seq": library_seq,
                "state_id": state_id,
            },
        )
        scan_manager.cancel_except(library_id)
        return {
            "status": "success",
            "library_id": library_id,
            "library_seq": library_seq,
            "state_id": state_id,
        }

    @app.get("/select-folder")
    def select():
        if request.method == "HEAD":
            return {"path": ""}
        if app.config.get("PICK_FOLDER"):
            return {"path": app.config["PICK_FOLDER"]()}
        result = subprocess.run(
            [
                sys.executable,
                "-X",
                "utf8",
                str(PROJECT / "backend" / "folder_dialog.py"),
            ],
            capture_output=True,
            encoding="utf8",
            check=True,
        )
        return {"path": result.stdout.strip()}

    @app.get("/base-models")
    def models():
        return list(MODELS) + ["Unknown"]

    @app.get("/folders")
    def folders():
        rel = request.args.get("path", "")
        folder = directory(g.root, rel)
        names = sorted(
            p.name
            for p in folder.iterdir()
            if p.name.lower() != "loracombine"
            and not p.is_symlink()
            and p.is_dir()
            and p.resolve() == p
        )
        return {
            "folders": names,
            "current_path": rel or "/",
            "can_go_back": folder != g.root,
        }

    @app.get("/lora-files")
    @app.get("/scan-all-loras")
    def listing():
        folder = None
        if request.path == "/lora-files":
            folder = request.args.get("path", "")
            directory(g.root, folder)
        directories = set()
        return {
            "library_id": g.library_id,
            "lora_files": index.scan(
                g.root,
                state,
                request.args,
                folder,
                ephemeral=request.method == "HEAD",
                directories=directories,
            ),
            "directories": sorted(directories),
            "current_path": folder or "/",
        }

    @app.post("/scan-tasks")
    def start_scan_task():
        data = request.get_json(silent=True)
        if data is not None and not isinstance(data, dict):
            raise BadRequest()
        body = data or {}
        force = bool(body.get("force") or request.args.get("force") in ("1", "true"))
        fresh = bool(body.get("fresh") or request.args.get("fresh") in ("1", "true"))
        raw_min_seq = body.get("min_mutation_seq", request.args.get("min_mutation_seq"))
        min_mutation_seq = None
        if raw_min_seq is not None:
            if isinstance(raw_min_seq, bool):
                raise BadRequest("Invalid min_mutation_seq")
            try:
                min_mutation_seq = int(raw_min_seq)
            except (TypeError, ValueError):
                raise BadRequest("Invalid min_mutation_seq") from None
        return scan_manager.start(
            g.root,
            g.library_id,
            force=force,
            fresh=fresh,
            min_mutation_seq=min_mutation_seq,
        )

    @app.get("/scan-tasks/<job_id>")
    def scan_task_status(job_id):
        # Validate current library identity under a brief lock, then release before
        # waiting so polling never blocks preview/detail/config requests.
        with lock():
            current = settings()
            base = current.get("lora_path")
            library_id = current.get("library_id")
            expected = request.headers.get(
                "X-Library-Id", request.args.get("library_id")
            )
            if expected is not None and expected != library_id:
                raise Conflict("Library changed")
            if not base:
                raise Conflict("Select a library first")
            root = Path(base)
            if not root.is_absolute() or not root.is_dir() or root.resolve() != root:
                raise NotFound("Library unavailable")
        try:
            since = int(request.args.get("since", "-1"))
            wait_ms = int(request.args.get("wait", "0"))
        except ValueError:
            raise BadRequest("Invalid scan task query") from None
        result = scan_manager.status(job_id, library_id, since=since, wait_ms=wait_ms)
        # Re-check library identity after waiting so a cross-window library
        # switch during long-poll immediately reports 409 Library changed
        # instead of returning a silent 200 cancelled.
        with lock():
            latest_id = settings().get("library_id")
        if latest_id != library_id or (
            result is not None and result.get("cancel_reason") == "library_changed"
        ):
            raise Conflict("Library changed")
        if result is None:
            raise NotFound("Scan task not found")
        return result

    @app.delete("/scan-tasks/<job_id>")
    def cancel_scan_task(job_id):
        result = scan_manager.cancel(job_id, g.library_id)
        if result is None:
            raise NotFound("Scan task not found")
        return result

    @app.get("/health")
    def health():
        if request.method != "HEAD":
            scan_job = request.headers.get("X-Scan-Job", request.args.get("scan_job"))
            cached_only = request.args.get("cached") in ("1", "true")
            if scan_job or cached_only:
                items = scan_manager.available_items(
                    g.library_id, job_id=scan_job, allow_active=cached_only
                )
                if items is not None:
                    return index.health(items)
        return index.health(
            index.scan(g.root, state, {}, ephemeral=request.method == "HEAD")
        )

    @app.post("/lora-click")
    def click():
        data = payload()
        name = leaf(data.get("lora_name"))
        term = index.term(data.get("search_term"))
        counts = index.clicks(state)

        def increment(group):
            group[name] = group.get(name, 0) + 1
            return group[name]

        result = {
            "global_clicks": increment(counts["global"]),
            "search_clicks": increment(counts["search"].setdefault(term, {}))
            if term
            else 0,
        }
        save(state / "clicks.json", counts)
        return result

    @app.post("/costume-preview")
    def costume_preview():
        data = payload()
        action = data.get("action", "assign")
        if action not in ("assign", "undo"):
            raise UnprocessableEntity("Invalid costume preview action")
        undo = action == "undo"
        change = data.get("undo") if undo else data
        required = {"filename", "image_id", "source_index", "target_index"}
        if undo:
            required.update(
                {
                    "added_to_target",
                    "restore_target_cover",
                    "restore_source_slots",
                    "restore_source_cover",
                }
            )
        if (
            not {"path", "lora_name", "expected_costumes"} <= data.keys()
            or not isinstance(change, dict)
            or not required <= change.keys()
        ):
            raise BadRequest("Missing costume preview fields")

        folder = directory(g.root, data["path"])
        model = model_path(folder, data["lora_name"])
        side = inside(folder, model.stem + ".json")
        record = load(side, {})
        rows = record.get("costumes")
        if not isinstance(rows, list):
            raise UnprocessableEntity("Expected a costume array")
        if not costumes.same_snapshot(rows, data["expected_costumes"]):
            raise Conflict("Config field changed")
        owned = set(images(safe_names(folder)).get(model.stem, []))
        name = change["filename"]
        if not isinstance(name, str) or name not in owned:
            raise Conflict("Costume preview changed")
        try:
            digest = image_id(picture(folder, name))
        except (NotFound, FileNotFoundError) as exc:
            raise Conflict("Costume preview changed") from exc
        if digest != change["image_id"]:
            raise Conflict("Costume preview changed")

        changed, inverse = costumes.edit_preview(rows, owned, change, undo)
        if changed:
            save(side, record)
            record_mutation(
                folder.relative_to(g.root).as_posix() if folder != g.root else "",
            )
        else:
            g.mutation_seq = scan_manager.mutation_seq(g.library_id)
        result = {
            "status": "success",
            "changed": changed,
            "has_config": True,
            "costumes": rows,
        }
        if not undo:
            result["undo"] = inverse
        return result

    @app.post("/update-config")
    def update():
        data = payload()
        model = model_path(
            directory(g.root, data.get("path", "")), data.get("lora_name")
        )
        side = inside(g.root, model.with_suffix(".json").relative_to(g.root).as_posix())
        record = load(side, {})
        if not isinstance(data.get("config"), dict):
            raise BadRequest()
        # Compare just the changed fields inside the same lock as the write.
        # The original unprefixed route also accepts legacy blind patches.
        if request.script_root == "/api" or "expected" in data:
            expected = data.get("expected")
            if (
                not isinstance(expected, dict)
                or expected.keys() != data["config"].keys()
            ):
                raise BadRequest("Expected original values for edited fields")
            for field, original in expected.items():
                key = ALIASES.get(field, field)
                current = record.get(key, record.get(field))
                if (
                    field == "activation_text"
                    and key not in record
                    and field not in record
                ):
                    meta, _ = index.parse(model)
                    current = index.sidecar(None, meta)[field]
                if current != original and current != data["config"][field]:
                    raise Conflict("Config field changed")
        for k, v in data["config"].items():
            if k == "costumes":
                v = costumes.validate(model, v)
                # Only read owned filenames, once each, inside the same write lock.
                if request.script_root == "/api" or "preview_versions" in data:
                    versions = data.get("preview_versions", {})
                    names = {name for row in v for name in row["previews"]}
                    if not isinstance(versions, dict) or not names.issubset(versions):
                        raise BadRequest("Expected costume preview versions")
                    for name in names:
                        if image_id(picture(model.parent, name)) != versions[name]:
                            raise Conflict("Costume preview changed")
            record[ALIASES.get(k, k)] = v
        save(side, record)
        record_mutation(
            model.parent.relative_to(g.root).as_posix()
            if model.parent != g.root
            else "",
        )
        return {"status": "success", "has_config": True}

    @app.get("/preview")
    @app.get("/png-info")
    def preview():
        path = picture(
            directory(g.root, request.args.get("path", "")), request.args.get("file")
        )
        expected = request.args.get("image_id")
        if expected is not None and expected != image_id(path):
            raise Conflict("Preview changed")
        if request.path == "/png-info":
            result = png_info.info(path)
            if request.script_root and result["seed"] is not None:
                result["seed"] = str(result["seed"])
            return result
        return send_file(path, max_age=0, etag=expected or True)

    @app.delete("/preview")
    def delete_preview():
        data = payload()
        rel = data.get("rel_path")
        token = data.get("confirmation")
        if (
            not isinstance(rel, str)
            or not rel.endswith(".safetensors")
            or not isinstance(token, str)
            or not token
        ):
            raise BadRequest("Expected rel_path and confirmation")
        name = leaf(data.get("filename"))
        folder, _, filename = rel.rpartition("/")
        model = inside(g.root, rel)
        directory(g.root, folder)
        files = safe_names(model.parent)
        pics = images(files).get(model.stem, [])
        if filename not in files or name not in pics:
            raise Conflict("Preview no longer belongs to this model")
        snapshot = preview_snapshot(model, pics)
        item = snapshot["items"][pics.index(name)]
        if item["confirmation"] != token:
            raise Conflict("Preview changed. Refresh and confirm again.")
        path = picture(model.parent, name)
        updates = costumes.updates(g.root, model, pics, {name: None})
        if updates:
            save(
                state / "pending.json",
                {
                    "root": str(g.root),
                    "moves": [],
                    "updates": updates,
                    "delete_preview": path.relative_to(g.root).as_posix(),
                    "image_id": item["image_id"],
                },
            )
            recover(g.root, state)
        else:
            path.unlink()
        record_mutation(folder)
        return {"status": "success"}

    @app.get("/previews")
    @app.post("/swap-preview")
    @app.post("/upload-preview")
    def gallery():
        data = (
            request.args
            if request.method in ("GET", "HEAD")
            else request.form
            if request.path == "/upload-preview"
            else payload()
        )
        rel = data.get("path", "")
        folder = directory(g.root, rel)
        model = model_path(folder, data.get("name") or data.get("lora_name"))
        files = safe_names(folder)
        pics = images(files).get(model.stem, [])
        if request.path == "/upload-preview":
            name = upload(
                folder,
                model.stem,
                costumes.reserved_previews(model),
                cover=pics[0] if pics else None,
            )
            record_mutation(
                folder.relative_to(g.root).as_posix() if folder != g.root else "",
            )
            return {
                "status": "success",
                "filename": name,
                "image_id": image_id(picture(folder, name)),
                "path": rel,
            }
        if request.method in ("GET", "HEAD"):
            # Config and image identities must describe the same locked revision.
            side_name = model.stem + ".json"
            side = inside(folder, side_name) if side_name in files else None
            meta, _ = index.parse(model)
            seq = scan_manager.mutation_seq(g.library_id)
            g.mutation_seq = seq
            return {
                **preview_snapshot(model, pics),
                "config": index.sidecar(side, meta),
                "has_config": side is not None,
                "mutation_seq": seq,
            }
        i = data.get("preview_index")
        if type(i) != int or i < 0:
            raise BadRequest()
        if i >= len(pics):
            if data.get("confirmation"):
                raise Conflict("Preview changed")
            raise BadRequest()
        if (
            "confirmation" in data
            and data["confirmation"]
            != preview_snapshot(model, pics)["items"][i]["confirmation"]
        ):
            raise Conflict("Preview changed")
        if i:
            a, b = picture(folder, pics[0]), picture(folder, pics[i])
            temp = inside(folder, uuid4().hex + ".tmp")
            main = inside(folder, a.with_suffix(b.suffix).name)
            other = inside(folder, b.with_suffix(a.suffix).name)
            costumes.check_swap(model, a, b, main, other)
            updates = costumes.updates(
                g.root, model, pics, {a.name: other.name, b.name: main.name}
            )
            move_batch(g.root, state, [(a, temp), (b, main), (temp, other)], updates)
            record_mutation(
                folder.relative_to(g.root).as_posix() if folder != g.root else "",
            )
        else:
            g.mutation_seq = scan_manager.mutation_seq(g.library_id)
        return {"status": "success"}

    @app.post("/move-lora")
    def move():
        data = payload()
        src = directory(g.root, data.get("sourcePath"))
        dst = directory(g.root, data.get("targetPath"))
        model = model_path(src, data.get("loraName"))
        side = inside(src, model.stem + ".json")
        pics = images(safe_names(src)).get(model.stem, [])
        names = [model.name] + ([side.name] if side.is_file() else []) + pics
        pairs = [(inside(src, n), inside(dst, n)) for n in names]
        # A numbered picture belongs to an exact stem before its parent.
        # Recompute ownership with the complete projected directory, in both directions.
        projected = safe_names(dst).union(names)
        if set(images(projected).get(model.stem, [])) != set(pics):
            raise Conflict("Moving would change preview ownership")
        updates = recipes.relocated(g.root, model, dst / model.name, pics)
        updates.update(
            costumes.updates(g.root, model, pics, {name: name for name in pics}, dst)
        )
        move_batch(g.root, state, pairs, updates)
        record_mutation(
            src.relative_to(g.root).as_posix() if src != g.root else "",
        )
        record_mutation(
            dst.relative_to(g.root).as_posix() if dst != g.root else "",
        )
        return {"status": "success", "moved_files": names}

    def checked_recipe(key):
        expected = request.args.get("revision")
        if request.method in ("GET", "HEAD"):
            if expected is None:
                return recipes.folder(g.root, key)
        else:
            expected = request.headers.get("If-Match", expected)
        if expected is None and request.method == "PUT":
            expected = payload().get("revision")
        if expected is None and request.script_root != "/api":
            return recipes.folder(g.root, key)
        try:
            folder = recipes.folder(g.root, key)
        except NotFound:
            raise Conflict("Recipe changed") from None
        if not isinstance(expected, str) or expected.strip('"') != recipes.revision(
            folder
        ):
            raise Conflict("Recipe changed")
        return folder

    @app.route("/lora-combinations", methods=["GET", "POST"])
    @app.route("/lora-combinations/<key>", methods=["GET", "PUT", "DELETE"])
    def combos(key=None):
        if key:
            folder = checked_recipe(key)
            if request.method == "DELETE":
                recipes.delete(folder)
                return {"status": "success"}
        available = None
        if request.method == "GET":
            available = scan_manager.available_items(
                g.library_id,
                job_id=request.headers.get("X-Scan-Job", request.args.get("scan_job")),
                allow_active=True,
            )
        elif request.method in ("POST", "PUT"):
            active_items = scan_manager.available_items(g.library_id, allow_active=True)
            if active_items:
                by_rel = {a["rel_path"]: a for a in active_items}
                requested = payload().get("loras")
                if isinstance(requested, list) and all(
                    isinstance(m, dict)
                    and (not m.get("rel_path") or m.get("rel_path") in by_rel)
                    for m in requested
                ):
                    available = active_items
        if available is None:
            available = index.scan(
                g.root, state, {}, ephemeral=request.method == "HEAD"
            )
        assets = {a["rel_path"]: a for a in available}
        if request.method in ("POST", "PUT"):
            return recipes.write(g.root, payload(), assets, key)
        if key:
            return recipes.read(
                folder / "config.json", load(folder / "config.json"), assets
            )
        return [recipes.read(p, d, assets) for p, d in recipes.configs(g.root)]

    @app.get("/combination-previews/<key>")
    @app.post("/combination-preview/<key>")
    @app.route("/combination-preview/<key>/<filename>", methods=["GET", "DELETE"])
    def combo_image(key, filename=None):
        folder = checked_recipe(key)
        if filename:
            path = picture(folder, filename)
            if request.method == "DELETE":
                if len(recipes.previews(folder)) <= 1:
                    raise BadRequest("Cannot delete the last preview")
                path.unlink()
                return {"status": "success", "revision": recipes.revision(folder)}
            return send_file(path)
        if request.method == "POST":
            name = upload(folder, "preview")
            return {
                "status": "success",
                "preview_path": f"/combination-preview/{quote(key)}/{name}",
                "revision": recipes.revision(folder),
            }
        return {
            "previews": recipes.previews(folder),
            "revision": recipes.revision(folder),
        }

    return app
