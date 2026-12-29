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
