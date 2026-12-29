import json
import sys

import pytest
from test_comfy_loader import host as host_fixture
from test_comfy_loader import row, run

host = host_fixture

CURVE = {
    "enabled": True,
    "start_strength": 0,
    "end_strength": 1,
    "curve": "cosine",
    "points": 8,
    "strength_list": "1, .3",
}


def test_missing_visual(host):
    with pytest.raises(ValueError, match="VisualLoRALoader"):
        run([row("a", strength_schedule=CURVE)])
    assert not host


def test_once(host, monkeypatch):
    import naiba_adapter as adapter
    from recipes_naiba import project

    rows = [
        row("a", strength_schedule=CURVE, strength_model=0, strength_clip=0),
        row("missing", enabled=False),
        row("b"),
    ]
    calls = []

    def delegate(model, clip, lora_data):
        calls.append(json.loads(lora_data))
        return 3, 4, '["a","b"]', lora_data, "", ""

    monkeypatch.setattr(adapter, "probe", lambda: delegate)
    out = run(rows)
    assert out[:2] == (3, 4) and calls == [project(rows)] == [json.loads(out[3])]
    assert not host and out[8]["engine"] == "naiba_visual"
    assert [r["schedule_active"] for r in out[8]["applied_rows"]] == [True, False]


def test_invalid(host, monkeypatch):
    import naiba_adapter as adapter

    monkeypatch.setattr(
        sys.modules["nodes"],
        "NODE_CLASS_MAPPINGS",
        {"VisualLoRALoader": object},
        raising=False,
    )
    with pytest.raises(ValueError, match="VisualLoRALoader"):
        adapter.probe()
    for schedule in [
        dict(CURVE, future=True),
        dict(CURVE, curve="wrong"),
        {"enabled": 1},
    ]:
        with pytest.raises(ValueError, match="strength_schedule"):
            run([row("a", strength_schedule=schedule)])
    assert not host


def test_wiring():
    from naiba_adapter import guard_graph

    ports = {"model": ["1", 0], "clip": ["1", 1], "lora_list": ["2", 3]}
    graph = {
        "3": {"class_type": "ListLoRALoader", "inputs": ports},
        "4": {"class_type": "Reroute", "inputs": {"value": ["2", 1]}},
    }
    guard_graph(graph, 2, False)
    with pytest.raises(ValueError, match="ListLoRALoader"):
        guard_graph(graph, 2, True)
    ports["clip"] = ["4", 0]
    with pytest.raises(ValueError, match="串联"):
        guard_graph(graph, 2, False)


def test_partial():
    from recipes_naiba import preview, selection

    rows = [
        row("a", role="character"),
        row("b", locked=True),
        row("d", seed=5, scene="secret"),
    ]
    saved = selection(rows, ["d", "b"])
    assert [r["name"] for r in saved] == ["b", "d"]
    assert not {"seed", "scene", "locked", "role", "row_id"} & saved[1].keys()
    with pytest.raises(ValueError):
        selection(rows, ["a"])
    old = [row("e"), row("b", locked=True, strength_model=1)]
    result = preview(old, saved, ["e"], True)
    assert result["rows"] == [dict(saved[1], row_id="e"), old[1]]
    assert preview(rows, [dict(saved[1], strength_model=1)], [], False)["rows"] == rows
    assert preview(rows, [dict(saved[1], strength_model=1)], [], True)["rows"][
        2
    ] == dict(rows[2], strength_model=1)


def test_copy():
    from recipes_naiba import imports, project

    items = project([row("a", enabled=False), row("b", strength_schedule=CURVE)])
    graph = {
        "nodes": [{"type": "VisualLoRALoader", "widgets_values": [json.dumps(items)]}]
    }
    assert imports(graph) == [items]
    assert imports(items) == [items]
    for bad in [
        [dict(items[0], unknown=True)],
        [dict(items[0], sha256="abc")],
        {"power": items},
    ]:
        with pytest.raises(ValueError):
            imports(bad)


def test_static_serial_and_unrelated():
    from naiba_adapter import guard_graph

    inputs = {"model": ["1", 0], "lora_name": "a"}
    graph = {"2": {"class_type": "LoraLoader", "inputs": inputs}}
    with pytest.raises(ValueError, match="串联"):
        guard_graph(graph, 1, False, [row("a")])
    guard_graph(graph, 1, False, [row("b")])
    inputs["model"] = ["3", 0]
    guard_graph(graph, 1, False, [row("a")])


def test_preserve_character_and_locked():
    from recipes_naiba import preview, project

    old = [row("a", role="character"), row("b", locked=True)]
    incoming = project([row("a", strength_clip=0), row("d")])
    assert preview(old, incoming, ["a", "b"], True)["rows"][:2] == old


def test_reserve_late_duplicate():
    from recipes_naiba import preview, project

    old = [row("a", strength_model=1)]
    incoming = project([row("b"), row("a")])
    out = preview(old, incoming, ["a"], False)
    assert out["rows"][0] == old[0]
    assert [r["name"] for r in out["rows"]] == ["a", "b"]


def test_disabled_schedule_native(host):
    r = row("b", strength_schedule=dict(CURVE, enabled=False))
    assert json.loads(run([r])[3])[0]["strength_schedule"] == r["strength_schedule"]
    assert host == [("b", 0.7, -0.4)]


@pytest.mark.parametrize("source", ["PrimitiveString", "PrimitiveStringMultiline"])
@pytest.mark.parametrize(
    ("kind", "port"),
    [
        ("ListLoRALoader", "lora_list"),
        ("VisualLoRALoader", "lora_data"),
        ("LoraReaderLoader", "snapshot"),
    ],
)
def test_independent_preset_connection(source, kind, port):
    from naiba_adapter import guard_graph

    def config(r):
        return json.dumps({"rows": [r]} if kind == "LoraReaderLoader" else [r])

    inputs = {"model": ["3", 0], "clip": ["3", 1], port: ["11", 0]}
    value = {"value": config(row("a"))}
    prompt = {
        "10": {"class_type": kind, "inputs": inputs},
        "11": {"class_type": source, "inputs": value},
    }
    with pytest.raises(ValueError, match="串联"):
        guard_graph(prompt, 3, False, [row("a")])
    inputs.update(model=["1", 0], clip=["1", 1])
    guard_graph(prompt, 3, False, [row("a")])
    inputs["clip"] = ["3", 1]
    value["value"] = config(row("c"))  # same digest, different name
    with pytest.raises(ValueError, match="串联"):
        guard_graph(prompt, 3, False, [row("a")])
    for other in [row("b"), row("a", enabled=False)]:
        value["value"] = config(other)
        guard_graph(prompt, 3, False, [row("a")])


def test_independent_loader_presets_and_unresolved_serial():
    from naiba_adapter import guard_graph

    inputs = {"model": ["3", 0], "lora_list": ["4", 3]}
    source = {
        "class_type": "LoraReaderLoader",
        "inputs": {"snapshot": json.dumps({"rows": [row("b")]})},
    }
    prompt = {"4": source, "10": {"class_type": "ListLoRALoader", "inputs": inputs}}
    guard_graph(prompt, 3, False, [row("a")])
    source["inputs"]["snapshot"] = json.dumps({"rows": [row("a")]})
    with pytest.raises(ValueError, match="重复加载"):
        guard_graph(prompt, 3, False, [row("a")])
    inputs["lora_list"] = ["5", 0]
    prompt["5"] = {"class_type": "PrimitiveString", "inputs": {"value": ["5", 0]}}
    with pytest.raises(TypeError, match="无法核对"):
        guard_graph(prompt, 3, False, [row("a")])
    inputs["model"] = ["1", 0]
    guard_graph(prompt, 3, False, [row("a")])


def test_naiba_path_spelling_without_digest():
    from naiba_adapter import guard_graph

    raw = json.dumps([{"name": r"style\a", "enabled": True}])
    graph = {
        "2": {
            "class_type": "ListLoRALoader",
            "inputs": {"model": ["1", 0], "lora_list": ["3", 0]},
        },
        "3": {"class_type": "PrimitiveString", "inputs": {"value": raw}},
    }
    with pytest.raises(ValueError, match="重复加载"):
        guard_graph(graph, 1, False, [row("style/a")])


@pytest.mark.parametrize(
    "alias", ["./a", "../a", "x/../a", "//a", r"x\..\a", "x/./sub//../a"]
)
def test_host_spelling(alias):
    from naiba_adapter import guard_graph

    inputs = {"model": ["1", 0], "lora_list": ["4", 0]}
    prompt = {
        "2": {"class_type": "ListLoRALoader", "inputs": inputs},
        "4": {"class_type": "Reroute", "inputs": {"": ["3", 0]}},
        "3": {
            "class_type": "PrimitiveString",
            "inputs": {"value": json.dumps([{"name": alias, "enabled": True}])},
        },
    }
    with pytest.raises(ValueError, match="重复加载"):
        guard_graph(prompt, 1, False, [row("x/a" if alias.startswith("x/./") else "a")])


@pytest.mark.parametrize("upstream", [True, False])
@pytest.mark.parametrize(
    ("kind", "port"),
    [
        ("LoraLoader", "lora_name"),
        ("LoraLoaderModelOnly", "lora_name"),
        ("ListLoRALoader", "lora_list"),
        ("VisualLoRALoader", "lora_data"),
        ("MultiLoraLoader", "lora_data"),
        ("MultiLoraLoaderOnlyModel", "lora_data"),
        ("LoraReaderLoader", "snapshot"),
    ],
)
def test_serial_file_identity(host, tmp_path, monkeypatch, kind, port, upstream):
    import identity
    from naiba_adapter import guard_graph

    current = {}
    peer = {}
    (current if upstream else peer)["model"] = ["4", 0]
    graph = {
        "1": {"class_type": "LoraReaderLoader", "inputs": current},
        "2": {"class_type": kind, "inputs": peer},
        "4": {
            "class_type": "Reroute",
            "inputs": {"wire": ["2" if upstream else "1", 0]},
        },
    }

    def check(name, enabled=True, loaded=True):
        items = [{"name": name, "enabled": enabled}]
        peer[port] = (
            name
            if port == "lora_name"
            else json.dumps({"rows": items} if port == "snapshot" else items)
        )
        guard_graph(graph, 1, False, [row("a", loaded=loaded)])

    (tmp_path / "soft").symlink_to(tmp_path / "a")
    (tmp_path / "hard").hardlink_to(tmp_path / "a")
    (tmp_path / "other").write_bytes(b"longer")
    reads = []
    digest = identity.digest

    def count(path):
        reads.append(path.name)
        return digest(path)

    monkeypatch.setattr(identity, "digest", count)
    for name in ("soft", "hard"):
        with pytest.raises(ValueError, match="重复加载"):
            check(name)
    check("other")
    assert not reads
    with pytest.raises(ValueError, match="重复加载"):
        check("c")
    check("b")
    assert reads == ["c", "b"]
    check("a", loaded=False)
    if port == "lora_name":
        peer.update(strength_model=0, strength_clip=0)
        check("a")
    else:
        check("a", enabled=False)


@pytest.mark.parametrize(
    "kind", ["ListLoRALoader", "MultiLoraLoader", "MultiLoraLoaderOnlyModel"]
)
def test_constant_branch(kind):
    from naiba_adapter import guard_graph

    port = "lora_list" if kind == "ListLoRALoader" else "lora_data"
    inputs = {"model": ["0", 0], port: ["1", 3]}
    graph = {"2": {"class_type": kind, "inputs": inputs}}
    guard_graph(graph, 1, False, [row("a")])
    with pytest.raises(ValueError, match=kind):
        guard_graph(graph, 1, True, [row("a")])
    inputs["model"] = ["1", 0]
    with pytest.raises(ValueError, match="串联"):
        guard_graph(graph, 1, False, [row("a")])


def test_only_active_and_sha_fallback(host):
    from test_comfy_loader import loader

    from naiba_adapter import guard_graph

    inputs = {
        "model": ["1", 0],
        "lora_list": json.dumps(
            [{"name": "missing", "enabled": True, "sha256": row("a")["sha256"].upper()}]
        ),
    }
    graph = {"2": {"class_type": "ListLoRALoader", "inputs": inputs}}
    with pytest.raises(ValueError, match="重复加载"):
        guard_graph(graph, 1, False, [row("a")])
    for only in (True, False):
        doc = {
            "schema_version": 1,
            "engine": "native",
            "words_only": only,
            "rows": [row("a", strength_model=int(only), strength_clip=0)],
        }
        loader.LoraReaderLoader().load(
            json.dumps(doc), model=None if only else 1, unique_id=1, prompt=graph
        )
    assert not host


def test_upstream_dynamic_and_distinct_roots(host, tmp_path, monkeypatch):
    from naiba_adapter import guard_graph

    paths = sys.modules["folder_paths"]
    second = tmp_path / "second"
    second.mkdir()
    (second / "alias").write_bytes(b"a")
    (second / "different").write_bytes(b"b")
    monkeypatch.setattr(paths, "get_folder_paths", lambda _: [tmp_path, second])

    def lookup(_, name):
        return next((p for p in (tmp_path / name, second / name) if p.is_file()), None)

    monkeypatch.setattr(paths, "get_full_path", lookup)
    inputs = {"lora_name": ["5", 0]}
    graph = {
        "1": {"class_type": "LoraReaderLoader", "inputs": {"clip": ["2", 1]}},
        "2": {"class_type": "LoraLoader", "inputs": inputs},
        "5": {"class_type": "CustomString", "inputs": {}},
    }
    with pytest.raises(TypeError, match="无法核对"):
        guard_graph(graph, 1, False, [row("a")])
    inputs["lora_name"] = "alias"
    with pytest.raises(ValueError, match="重复加载"):
        guard_graph(graph, 1, False, [row("a")])
    inputs["lora_name"] = "different"
    guard_graph(graph, 1, False, [row("a")])
