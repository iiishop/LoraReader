import json
import threading
from types import SimpleNamespace
from urllib.request import urlopen

import webview
from webview.event import Event
from werkzeug.serving import make_server

import app
from lora_reader import create_app


def test_build_cache(tmp_path, monkeypatch):
    (tmp_path / "src").mkdir()
    source = tmp_path / "src/main.ts"
    source.write_text("v1")
    calls = []

    def build(cmd, cwd, check):
        calls.append(cmd[1:])
        if cmd[-1] == "build":
            (cwd / "dist").mkdir(exist_ok=True)
            (cwd / "dist/index.html").write_text("ok")

    monkeypatch.setattr(app.subprocess, "run", build)
    monkeypatch.setattr(app.shutil, "which", lambda name: name)
    app.ensure_client(tmp_path, False)
    app.ensure_client(tmp_path, False)
    assert calls == [["ci"], ["run", "build"]]
    source.write_text("v2")
    app.ensure_client(tmp_path, False)
    app.ensure_client(tmp_path, True)
    assert len(calls) == 6


def test_desktop_lifecycle(tmp_path, monkeypatch):
    settings = tmp_path / "window.json"
    settings.write_text("bad")
    api = create_app(tmp_path)
    window = SimpleNamespace(
        events=SimpleNamespace(resized=Event(None, True)),
        width=1050,
        height=700,
        create_file_dialog=lambda mode: ["picked"],
    )
    sizes = []

    def create(title, url, width, height, **kwargs):
        assert "2.0" in title
        sizes.append((width, height))
        return window

    monkeypatch.setattr(webview, "create_window", create)
    with make_server("127.0.0.1", 0, api, threaded=True) as server:
        url = f"http://127.0.0.1:{server.server_port}"

        def start():
            with urlopen(url + "/api/select-folder", timeout=3) as response:
                assert json.load(response) == {"path": "picked"}
            window.events.resized.set(1050, 700)

        monkeypatch.setattr(webview, "start", start)
        before = set(threading.enumerate())
        app.desktop(api, server, url, settings)
        assert set(threading.enumerate()) <= before
        assert app.window_size(settings) == (1050, 700)
        assert sizes == [(1280, 840)]
