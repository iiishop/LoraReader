import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

ROOT = Path(__file__).resolve().parents[1]
plugin = sys.modules.setdefault("_bridge_plugin", ModuleType("_bridge_plugin"))
plugin.__path__ = [str(ROOT)]
from _bridge_plugin import identity, portable_recipe, reader_bridge, security


def test_paths(tmp_path):
    data = json.loads((ROOT / "fixtures/windows_paths_sample.json").read_text())
    for name in data["invalid"] + data["legacy"]:
        with pytest.raises(ValueError):
            identity.relative(name)
    for old, new in zip(data["legacy"], data["registered"], strict=True):
        assert identity.legacy(old, data["registered"]) == new
    with pytest.raises(ValueError):
        identity.legacy("/Same.safetensors", data["registered"])
    outside = tmp_path / "outside"
    outside.touch()
    base = tmp_path / "root"
    base.mkdir()
    (base / "link").symlink_to(outside)
    assert not identity.Registry([base], ["link"]).files


def test_catalog(tmp_path):
    sub = tmp_path / "IL"
    names = [f"{i}/中文 +#%/Same.safetensors" for i in range(938)] + [
        "ROOT.safetensors"
    ]
    for name in names:
        path = sub / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    registry = identity.Registry([tmp_path], ["IL/" + x for x in names])
    rows = registry.catalog(sub, [{"rel_path": x} for x in names])
    assert [(r["rel_path"], r["name"]) for r in rows] == [(n, "IL/" + n) for n in names]
    first = tmp_path / "first"
    (first / "IL").mkdir(parents=True)
    (first / "IL" / names[-1]).touch()
    registry = identity.Registry([first, tmp_path], ["IL/" + names[-1]])
    assert registry.catalog(sub, [{"rel_path": names[-1]}])[0]["status"] == "shadowed"


def test_confirm_and_relocate(tmp_path):
    file = tmp_path / "a"
    file.write_bytes(b"header1")
    reg = identity.Registry([tmp_path], ["a"])
    row = {"row_id": "r", "name": "a", "header_hash": "bad"}
    snap = {"schema_version": 1, "rows": [row], "extension": {"x": 1}}

    def check(**kwargs):
        return portable_recipe.verify(snap, reg, **kwargs)

    first = check()
    assert not first["ready"]
    candidate = first["items"][0]["candidates"][0]
    assert len(candidate["sha256"]) == 64
    snap = check(choices={"r": candidate})["snapshot"]
    assert check()["ready"] and "sha256" not in row
    file.rename(tmp_path / "b")
    file.write_bytes(b"header2")
    assert check(force=True)["items"][0]["status"] == "changed"
    file.unlink()
    reg = identity.Registry([tmp_path], ["b"])
    assert not check()["ready"]
    result = check(locate=True)
    assert result["items"][0]["status"] == "relocated"
    assert not result["ready"]
    confirmed = check(choices={"r": result["items"][0]["candidates"][0]})
    snap = confirmed["snapshot"]
    assert confirmed["items"][0]["name"] == snap["rows"][0]["name"] == "b"
    assert confirmed["items"] == check(force=True)["items"]
    assert snap["extension"] == {"x": 1}
    snap["rows"].append(dict(snap["rows"][0], row_id="s"))
    assert not check()["ready"]
    snap["rows"][1].update(enabled=False, name="missing")
    assert check()["ready"]


def test_guard():
    host = "localhost:8188"

    def guard(headers, listen="127.0.0.1"):
        security.guard(headers, host, "http", "127.0.0.1", listen, True)

    guard({"Origin": "http://" + host})
    for h in (
        {"Origin": "null"},
        {"Origin": "http://localhost"},
        {"Sec-Fetch-Site": "cross-site"},
    ):
        with pytest.raises(PermissionError):
            guard(h)
    with pytest.raises(PermissionError):
        guard({}, "127.0.0.1,0.0.0.0")


def test_legacy_preview():
    items = [{"filename": n} for n in ("a+b.png", "a b.png")]
    assert reader_bridge.cover("/preview?path=&file=a+b.png", "", items) is None
    assert reader_bridge.cover("/preview?path=&file=a%2Bb.png", "", items) == items[0]
    assert (
        reader_bridge.cover("https://example.org/preview?file=a+b.png", "", items)
        is None
    )


def test_session(tmp_path, monkeypatch):
    from http.client import HTTPConnection
    from threading import Thread

    from PIL import Image
    from werkzeug.serving import make_server

    from lora_reader import create_app

    root = tmp_path / "库"
    root.mkdir()
    model = root / "A + #%图.safetensors"
    model.write_bytes(b"invalid header")
    Image.new("RGB", (1, 1)).save(model.with_suffix(".png"))
    app = create_app(tmp_path / "state")

    def select():
        return (
            app.test_client()
            .post("/api/config", json={"lora_path": str(root)})
            .json["library_id"]
        )

    lid = select()
    requests = []

    def record(env, start):
        requests.append((env["REQUEST_METHOD"], env["PATH_INFO"]))
        return app(env, start)

    server = make_server("127.0.0.1", 0, record)
    thread = Thread(target=server.serve_forever)
    thread.start()

    def connection(host, port, timeout):
        assert (host, port) == ("127.0.0.1", 5000)
        return HTTPConnection(host, server.server_port, timeout=timeout)

    monkeypatch.setattr(reader_bridge, "HTTPConnection", connection)
    monkeypatch.setattr(
        identity.Registry, "current", lambda: identity.Registry([root], [model.name])
    )
    bridge = reader_bridge.Bridge()
    try:
        assert bridge.status()["counts"]["matched"] == 1
        assert bridge.status()["library_id"] == lid
        with pytest.raises(reader_bridge.Changed):
            bridge.request("catalog", lid, None, {})
        token = bridge.request("bind", lid, None, {"confirm": True, "library_id": lid})[
            "session"
        ]
        params = {"rel_path": model.name}
        pics = bridge.request("previews", lid, token, params)
        item = pics["items"][0]
        image = {
            **params,
            "file": item["filename"],
            "image_id": item["image_id"],
            "library_id": lid,
        }
        assert (
            bridge.request("image", lid, token, image)[0]
            == model.with_suffix(".png").read_bytes()
        )
        original = bridge.preview

        def delayed(*args):
            result = original(*args)
            assert select() != lid
            return result

        monkeypatch.setattr(bridge, "preview", delayed)
        with pytest.raises(reader_bridge.Changed):
            bridge.request("previews", lid, token, params)
        with pytest.raises(reader_bridge.Changed):
            bridge.request("catalog", lid, token, {})
        assert requests.count(("GET", "/api/scan-all-loras")) == 1
        assert all(method == "GET" for method, _ in requests)
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def test_unrelated_rebind_and_no_target_override(tmp_path):
    (tmp_path / "renamed").write_bytes(b"model")
    reg = identity.Registry([tmp_path], ["renamed"])
    snapshot = {"schema_version": 1, "rows": [{"row_id": "r", "name": "old"}]}
    preview = portable_recipe.verify(snapshot, reg)
    assert preview["registered"] == ["renamed"]
    candidate = portable_recipe.verify(snapshot, reg, propose={"r": "renamed"})
    assert not candidate["ready"]
    selected = candidate["items"][0]["candidates"][0]
    assert portable_recipe.verify(snapshot, reg, choices={"r": selected})["ready"]
    with pytest.raises(ValueError):
        reader_bridge.Bridge().request(
            "status", None, None, {"url": "https://example.org"}
        )
    with pytest.raises(ValueError):
        reader_bridge.portable(
            "recipes/portable/export", {"snapshot": dict(snapshot, api_key="secret")}
        )


def test_registered_separator(tmp_path):
    model = tmp_path / "dir" / "X"
    model.parent.mkdir()
    model.touch()
    registry = identity.Registry([tmp_path], ["dir\\X"], separator="\\")
    assert registry.catalog(tmp_path, [{"rel_path": "dir/X"}])[0]["name"] == "dir\\X"
    assert identity.legacy("/dir\\X", registry.files) == "dir/X"
    assert registry.execution_name("dir/X") == "dir\\X"
    with pytest.raises(ValueError):
        identity.relative("dir\\X")


def test_no_routes_without_middleware_host(monkeypatch):
    from types import SimpleNamespace

    host = SimpleNamespace(instance=SimpleNamespace())
    monkeypatch.setitem(sys.modules, "server", SimpleNamespace(PromptServer=host))
    reader_bridge.register_routes(object())


def test_live_mapping_cannot_fall_through_to_second_root(tmp_path, monkeypatch):
    first, second = tmp_path / "one", tmp_path / "two"
    name = "IL/item.safetensors"
    for base in (first, second):
        (base / "IL").mkdir(parents=True)
        (base / name).write_bytes(base.name.encode())
    monkeypatch.setattr(
        identity.Registry, "current", lambda: identity.Registry([first, second], [name])
    )
    api = reader_bridge.Bridge()
    monkeypatch.setattr(reader_bridge, "bridge", api)
    monkeypatch.setattr(api, "config", lambda: ("id", first / "IL"))
    rel = "item.safetensors"
    monkeypatch.setattr(
        reader_bridge,
        "read",
        lambda *_: {"library_id": "id", "lora_files": [{"rel_path": rel}]},
    )
    assert api.status()["counts"]["matched"] == 1
    token = api.request("bind", "id", None, {"confirm": True, "library_id": "id"})[
        "session"
    ]
    row = {"row_id": "1", "name": name, "reader_rel_path": rel}
    data = {"snapshot": {"schema_version": 1, "library_ref": "id", "rows": [row]}}
    endpoint = "recipes/portable/import"
    option = reader_bridge.portable(endpoint, data)["items"][0]["candidates"][0]
    (first / name).unlink()
    assert not any(
        r["status"] == "matched"
        for r in api.request("catalog", "id", token, {})["items"]
    )
    with pytest.raises(reader_bridge.Changed):
        reader_bridge.portable(endpoint, data, "id", token)
    other = reader_bridge.portable(endpoint, data)["items"][0]["candidates"][0]
    assert other["sha256"] != option["sha256"]
    data["choices"] = {"1": other}
    with pytest.raises(reader_bridge.Changed):
        reader_bridge.portable(endpoint, data, "id", token)
    assert (
        reader_bridge.portable(endpoint, data)["snapshot"]["rows"][0]["reader_rel_path"]
        is None
    )


@pytest.mark.parametrize("replacement", [None, b"other", b"original"])
def test_disabled_missing_keeps_history_during_bound_add(
    tmp_path, monkeypatch, replacement
):
    first, second = tmp_path / "first", tmp_path / "second"
    first.mkdir()
    second.mkdir()
    a, b = "A.safetensors", "B.safetensors"
    (first / a).write_bytes(b"original")
    (first / b).write_bytes(b"B")
    if replacement:
        (second / a).write_bytes(replacement)
    monkeypatch.setattr(
        identity.Registry, "current", lambda: identity.Registry([first, second], [a, b])
    )
    api = reader_bridge.Bridge()
    monkeypatch.setattr(reader_bridge, "bridge", api)
    monkeypatch.setattr(api, "config", lambda: ("lib", first))
    monkeypatch.setattr(
        reader_bridge,
        "read",
        lambda *_: {
            "library_id": "lib",
            "lora_files": [{"rel_path": a}, {"rel_path": b}],
        },
    )
    assert api.status()["counts"]["matched"] == 2
    token = api.request("bind", "lib", None, {"confirm": True, "library_id": "lib"})[
        "session"
    ]
    history = {
        "row_id": "a",
        "name": a,
        "reader_rel_path": a,
        "sha256": identity.digest(first / a),
        "enabled": False,
    }
    draft = {
        "schema_version": 1,
        "library_ref": "lib",
        "rows": [
            history.copy(),
            {"row_id": "b", "name": b, "reader_rel_path": b, "enabled": True},
        ],
    }
    (first / a).unlink()

    def submit(snapshot, endpoint="recipes/portable/import", **options):
        return reader_bridge.portable(
            endpoint, {"snapshot": snapshot, **options}, "lib", token
        )

    preview = submit(draft)
    assert not preview["ready"]
    assert preview["items"][0]["status"] == "missing"
    assert not preview["items"][0]["candidates"]
    choice = preview["items"][1]["candidates"][0]
    confirmed = submit(preview["snapshot"], choices={"b": choice})
    verified = submit(confirmed["snapshot"], "identity/verify")
    for result in (confirmed, verified):
        assert result["ready"]
        assert result["snapshot"]["rows"][0] == history
        assert result["snapshot"]["rows"][1]["sha256"] == identity.digest(first / b)
    if replacement:
        fallback = {"name": a, "sha256": identity.digest(second / a)}
        rebound = submit(verified["snapshot"], choices={"a": fallback})
        assert rebound["snapshot"]["rows"][0]["reader_rel_path"] is None
    draft["rows"][0]["enabled"] = True
    with pytest.raises(reader_bridge.Changed):
        submit(draft, "identity/verify")
    monkeypatch.setattr(api, "config", lambda: ("new", first))
    with pytest.raises(reader_bridge.Changed):
        submit(verified["snapshot"], "identity/verify")
