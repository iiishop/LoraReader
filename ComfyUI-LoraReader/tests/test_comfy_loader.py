import hashlib
import importlib.util
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).parents[1]))
spec = importlib.util.spec_from_file_location(
    "lr_loader", Path(__file__).parents[1] / "loader.py"
)
loader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(loader)


@pytest.fixture
def host(tmp_path, monkeypatch):
    calls = []

    def apply(self, model, clip, name, m, c):
        calls.append((name, m, c))
        return model, clip

    monkeypatch.setitem(
        sys.modules,
        "nodes",
        SimpleNamespace(LoraLoader=type("Native", (), {"load_lora": apply})),
    )
    monkeypatch.setitem(
        sys.modules,
        "folder_paths",
        SimpleNamespace(
            get_filename_list=lambda _: [p.name for p in tmp_path.iterdir()],
            get_folder_paths=lambda _: [str(tmp_path)],
            get_full_path=lambda _, n: str(tmp_path / n),
        ),
    )
    for name in ("a", "b", "c"):
        (tmp_path / name).write_text("a" if name == "c" else name)
    return calls


def row(name, **changes):
    return dict(
        {
            "row_id": name,
            "name": name,
            "enabled": True,
            "strength_model": 0.7,
            "strength_clip": -0.4,
            "trigger_words": "x, (y,z)",
            "sha256": hashlib.sha256(
                ("a" if name == "c" else name).encode()
            ).hexdigest(),
        },
        **changes,
    )


def run(rows, model=1, clip=2, **changes):
    snapshot = dict(
        {
            "schema_version": 1,
            "snapshot_id": "id",
            "engine": "native",
            "rows": rows,
            "scene": " x ",
        },
        **changes,
    )
    return loader.LoraReaderLoader().load(
        json.dumps(snapshot), model=model, clip=clip, scene_in="raw", negative_in="bad"
    )


def test_native(host):
    out = run([row("b"), row("missing", enabled=False), row("a")])
    assert len(out) == 9 and out[:2] == (1, 2)
    assert host == [("b", 0.7, -0.4), ("a", 0.7, -0.4)]
    assert json.loads(out[2]) == ["b", "a"] and len(json.loads(out[3])) == 3
    assert out[5:8] == ("x, (y,z)", "x, (y,z),  x , raw", "bad")
    assert out[8]["resolved_positive"] == out[6]
    assert run([])[:2] == run([row("missing", enabled=False)])[:2] == (1, 2)
    assert run([row("a", strength_model=0, strength_clip=0)])[5] == ""
    assert len(host) == 2


def test_ports(host):
    run([row("a")], clip=None)
    run([row("a")], model=None)
    assert run([row("a")], None, None, words_only=True)[2] == "[]"
    assert host == [("a", 0.7, 0), ("a", 0, -0.4)]


@pytest.mark.parametrize(
    "rows,opts",
    [
        ([row("a"), row("c")], {}),
        ([row("a"), row("missing")], {}),
        ([row("a", sha256="0" * 64)], {}),
        ([row("a", strength_clip=True)], {}),
        ([row("a", strength_model=101)], {}),
        ([row("a", strength_model=float("nan"))], {}),
        ([row("a", strength_schedule={"start": 0})], {}),
        ([], {"engine": "other"}),
        ([], {"schema_version": 2}),
        ([], {"model": None, "clip": None}),
        ([row("a", strength_model=0)], {"clip": None}),
    ],
)
def test_preflight(host, rows, opts):
    with pytest.raises(ValueError):
        run(rows, **opts)
    assert not host


@pytest.mark.parametrize(
    "name", ["../a", "a//b", "/a", "C:/a", "\\\\host\\a", "a\0", "a/./b"]
)
def test_invalid_name(host, name):
    with pytest.raises(ValueError):
        run([row(name, enabled=False)])


def test_frozen_take(host):
    r = row(
        "a",
        role="style",
        extension={"v": 1},
        trigger_mode="core_only",
        extra_triggers=["x", "more"],
    )
    take = run([r], extension=[1, 2])[8]
    assert take["take_version"] == 1
    assert take["snapshot"]["extension"] == [1, 2] and take["snapshot"]["rows"][0] == r
    assert take["applied_rows"][0]["effective_m"] == 0.7
    assert take["resolved_positive"] == "x, (y,z), more,  x , raw"
    assert take["take_id"] != run([r])[8]["take_id"]
    assert (
        run([r], preserve_original_prompt=True, original_positive="old {a|b}")[6]
        == "old {a|b}, raw"
    )
    assert run([r], None, None, words_only=True)[8]["applied_rows"] == []


def test_fixed_ports():
    cls = loader.LoraReaderLoader
    assert cls.INPUT_TYPES()["required"]["snapshot"][1]["dynamicPrompts"] is False
    assert cls.RETURN_NAMES == (
        "model",
        "clip",
        "lora_names",
        "preset_json",
        "lora_info",
        "trigger_words",
        "positive",
        "negative",
        "take",
    )
    assert cls.RETURN_TYPES == ("MODEL", "CLIP", *("STRING",) * 6, "LR_TAKE")


def test_escape_link(host, tmp_path):
    outside = tmp_path.parent / "outside"
    outside.write_text("a")
    (tmp_path / "escape").symlink_to(outside)
    with pytest.raises(ValueError):
        run([row("escape", sha256=row("a")["sha256"])])
    assert not host


def test_registration(monkeypatch):
    package = "lr_test_plugin"
    init = Path(__file__).parents[1] / "__init__.py"
    spec = importlib.util.spec_from_file_location(package, init)
    plugin = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, package, plugin)
    registered = []
    routes = SimpleNamespace(post=lambda path: lambda fn: registered.append(path))
    monkeypatch.setitem(
        sys.modules,
        "server",
        SimpleNamespace(
            PromptServer=SimpleNamespace(instance=SimpleNamespace(routes=routes))
        ),
    )
    gallery = SimpleNamespace(
        register_routes=registered.append,
        NODE_CLASS_MAPPINGS={"extra": object},
        NODE_DISPLAY_NAME_MAPPINGS={"extra": "Example"},
    )
    monkeypatch.setitem(sys.modules, package + ".gallery", gallery)
    spec.loader.exec_module(plugin)
    assert registered == ["/lorareader/v1/bind", routes]
    assert plugin.NODE_CLASS_MAPPINGS["extra"] is object
    assert plugin.NODE_DISPLAY_NAME_MAPPINGS["extra"] == "Example"

    def broken(name):
        raise ModuleNotFoundError(name="missing_dependency")

    monkeypatch.setattr(plugin, "import_module", broken)
    with pytest.raises(ModuleNotFoundError):
        plugin.register(package, routes)


def test_changed_file_during_execution(host, monkeypatch, tmp_path):
    def change_file(self, model, clip, *args):
        (tmp_path / "a").write_text("different")
        return model, clip

    monkeypatch.setattr(sys.modules["nodes"].LoraLoader, "load_lora", change_file)
    with pytest.raises(ValueError, match="changed"):
        run([row("a")])


def test_exact_layers(host):
    a = row(
        "a",
        trigger_words=r"one\,two， [a,b], {c,d}, one",
        costume={"prompt": ["one", "two,three"]},
    )
    assert run([a])[5] == r"one\,two, [a,b], {c,d}, one, two,three"
    assert run([dict(a, trigger_mode="costume_only")])[5] == "one, two,three"
    assert run([dict(a, trigger_mode="manual")])[5] == ""
    assert run([a])[8]["word_sources"]["one"] == [
        {"row_id": "a", "layer": "core_only"},
        {"row_id": "a", "layer": "costume_only"},
    ]
