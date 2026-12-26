"""Local same-origin API used by the bundled Vue client."""

import subprocess
import sys
from pathlib import Path
from uuid import uuid4

from filelock import FileLock, Timeout
from flask import Flask, g, request, send_file
from PIL import Image, UnidentifiedImageError
from werkzeug.exceptions import BadRequest, Conflict, Forbidden, HTTPException, NotFound

from . import index, png_info, recipes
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
    recover,
    safe_names,
    save,
)
from .safetensors_meta import MODELS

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


def upload(folder, base):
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
    n = 0
    while True:
        name = base + (f"_{n}" if n else "")
        suffixes = IMAGES | {".safetensors"} if n else IMAGES
        if not any(inside(folder, name + suffix).exists() for suffix in suffixes):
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
    app.config.update(
        MAX_CONTENT_LENGTH=64 * 1024 * 1024, TRUSTED_HOSTS=["127.0.0.1", "localhost"]
    )
    lock = FileLock(state / "library.lock", timeout=15)

    @app.before_request
    def prepare():
        if request.headers.get(
            "Origin", request.host_url.rstrip("/")
        ) != request.host_url.rstrip("/"):
            raise Forbidden()
        if request.headers.get("Sec-Fetch-Site") == "cross-site":
            raise Forbidden()
        if request.endpoint in ("static", "home", "icon", "select", "models", None):
            return
        lock.acquire()
        g.locked = True
        if request.endpoint == "configuration":
            return
        base = load(config, {}).get("lora_path")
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
        if g.pop("locked", False):
            lock.release()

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
            return load(config, {"lora_path": ""})
        base = payload().get("lora_path")
        if (
            not isinstance(base, str)
            or not Path(base).is_absolute()
            or not Path(base).is_dir()
        ):
            raise BadRequest("Invalid library")
        if (state / "pending.json").exists():
            previous = Path(load(config)["lora_path"])
            if not previous.is_dir() or previous.resolve() != previous:
                raise Conflict("Restore previous library first")
            recover(previous, state)
        save(config, {"lora_path": str(Path(base).resolve())})
        return {"status": "success"}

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
        return {
            "lora_files": index.scan(
                g.root, state, request.args, folder, ephemeral=request.method == "HEAD"
            ),
            "current_path": folder or "/",
        }

    @app.get("/health")
    def health():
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
        for k, v in data["config"].items():
            record[ALIASES.get(k, k)] = v
        save(side, record)
        return {"status": "success", "has_config": True}

    @app.get("/preview")
    @app.get("/png-info")
    def preview():
        path = picture(
            directory(g.root, request.args.get("path", "")), request.args.get("file")
        )
        return (
            png_info.info(path)
            if request.path == "/png-info"
            else send_file(path, max_age=0)
        )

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
        if request.path == "/upload-preview":
            return {
                "status": "success",
                "filename": upload(folder, model.stem),
                "path": rel,
            }
        pics = images(safe_names(folder)).get(model.stem, [])
        if request.method in ("GET", "HEAD"):
            return {"previews": [preview_url(rel.strip("/"), n) for n in pics]}
        i = data.get("preview_index")
        if type(i) != int or not 0 <= i < len(pics):
            raise BadRequest()
        if i:
            a, b = picture(folder, pics[0]), picture(folder, pics[i])
            temp = inside(folder, uuid4().hex + ".tmp")
            main = inside(folder, a.with_suffix(b.suffix).name)
            other = inside(folder, b.with_suffix(a.suffix).name)
            if main == b:
                raise Conflict("Ambiguous preview names")
            move_batch(g.root, state, [(a, temp), (b, main), (temp, other)], {})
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
        move_batch(g.root, state, pairs, updates)
        return {"status": "success", "moved_files": names}

    @app.route("/lora-combinations", methods=["GET", "POST"])
    @app.route("/lora-combinations/<key>", methods=["GET", "PUT", "DELETE"])
    def combos(key=None):
        if key:
            folder = recipes.folder(g.root, key)
            if request.method == "DELETE":
                recipes.delete(folder)
                return {"status": "success"}
        assets = {
            a["rel_path"]: a
            for a in index.scan(g.root, state, {}, ephemeral=request.method == "HEAD")
        }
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
        folder = recipes.folder(g.root, key)
        if filename:
            path = picture(folder, filename)
            if request.method == "DELETE":
                if len(recipes.previews(folder)) <= 1:
                    raise BadRequest("Cannot delete the last preview")
                path.unlink()
                return {"status": "success"}
            return send_file(path)
        if request.method == "POST":
            name = upload(folder, "preview")
            return {
                "status": "success",
                "preview_path": f"/combination-preview/{key}/{name}",
            }
        return {"previews": recipes.previews(folder)}

    return app
