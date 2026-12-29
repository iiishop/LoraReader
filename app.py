import argparse
import hashlib
import logging
import shutil
import subprocess
import threading
import webbrowser
from pathlib import Path

from werkzeug.serving import make_server

from lora_reader import PROJECT, create_app
from lora_reader.files import load, save

logger = logging.getLogger(__name__)


def fingerprint(root, paths):
    digest = hashlib.sha256()
    for path in sorted(paths):
        if path.is_file():
            digest.update(path.relative_to(root).as_posix().encode())
            digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def ensure_client(client, rebuild):
    dist = client / "dist"
    stamp = dist / ".build.json"
    inputs = [
        client / name
        for name in (
            "package.json",
            "package-lock.json",
            "index.html",
            "vite.config.js",
            "tsconfig.json",
        )
    ]
    for folder in ("src", "public"):
        inputs.extend((client / folder).rglob("*"))
    source = fingerprint(client, inputs)

    def output():
        return fingerprint(dist, (p for p in dist.rglob("*") if p != stamp))

    if not rebuild and (dist / "index.html").is_file():
        try:
            if load(stamp, {}) == {"source": source, "output": output()}:
                return
        except (ValueError, OSError):
            pass
    npm = shutil.which("npm")
    if not npm:
        raise SystemExit("Install Node.js and npm to build the Vue client.")
    subprocess.run([npm, "ci"], cwd=client, check=True)
    subprocess.run([npm, "run", "build"], cwd=client, check=True)
    save(stamp, {"source": source, "output": output()})


def window_size(path):
    try:
        data = load(path, {})
        w, h = data.get("width"), data.get("height")
        if (
            type(w) is int
            and type(h) is int
            and 540 <= w <= 16384
            and 340 <= h <= 16384
        ):
            return w, h
    except (ValueError, OSError):
        logger.warning("Cannot read window size, using defaults")
    return 1280, 840


def desktop(app, server, url, settings):
    import webview

    size = window_size(settings)
    window = webview.create_window(
        "LoraReader 2.0", url, width=size[0], height=size[1], min_size=(540, 340)
    )

    def resized(width, height):
        nonlocal size
        if width >= 540 and height >= 340:
            size = int(width), int(height)

    def pick():
        selected = window.create_file_dialog(webview.FileDialog.FOLDER)
        return selected[0] if selected else ""

    window.events.resized += resized
    app.config["PICK_FOLDER"] = pick
    worker = threading.Thread(target=server.serve_forever)
    worker.start()
    try:
        webview.start()
    finally:
        manager = app.extensions.get("scan_manager")
        if manager:
            manager.shutdown()
        server.shutdown()
        worker.join()
        try:
            save(settings, {"width": size[0], "height": size[1]})
        except OSError:
            logger.exception("Could not save window size")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--browser", action="store_true")
    parser.add_argument(
        "--rebuild", action="store_true", help="Force a clean Vue build"
    )
    args = parser.parse_args()
    ensure_client(PROJECT / "LoraReader", args.rebuild)
    app = create_app()
    url = "http://127.0.0.1:5000"
    with make_server("127.0.0.1", 5000, app, threaded=True) as server:
        # Wait for active file operations when server_close runs.
        server.daemon_threads = False
        if args.browser:
            print(url, flush=True)
            webbrowser.open(url)
            try:
                server.serve_forever()
            finally:
                manager = app.extensions.get("scan_manager")
                if manager:
                    manager.shutdown()
            return
        desktop(app, server, url, Path.home() / ".lorareader/window.json")


if __name__ == "__main__":
    main()
