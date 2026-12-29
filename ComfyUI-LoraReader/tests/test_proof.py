import importlib
import json
import sys
from pathlib import Path

import pytest
from PIL import Image
from PIL.PngImagePlugin import PngInfo

sys.path.insert(0, str(Path(__file__).parents[1]))
proof = importlib.import_module("proof")
store = importlib.import_module("proof_store")
A, B, C = ("a" * 64, "b" * 64, "c" * 64)


def record(key, base, weight):
    row = {
        "row_id": "1",
        "name": "ink.safetensors",
        "sha256": A,
        "enabled": True,
        "strength_model": weight,
        "strength_clip": 0.4,
        "role": "style",
    }
    off = dict(row, row_id="2", name="off", enabled=False, sha256=C)
    return {
        "schema_version": 1,
        "proof_id": key,
        "scope": "verified",
        "ckpt_sha256": base,
        "engine": "native",
        "snapshot": {"schema_version": 1, "rows": [row, off], "engine": "native"},
        "applied_rows": [dict(row, effective_m=weight, effective_c=0.4)],
    }


def test_frozen_and_explicit(tmp_path):
    db = store.Archive(tmp_path)
    for key, base, m in [("first", B, 0.2), ("second", C, 0.7)]:
        r = record(key, base, m)
        db.add(r, key + ".png", base)
        r["snapshot"]["rows"].clear()
        assert not db.weights(A, base, "native")
        db.remember(key, A)
    db = store.Archive(tmp_path)
    assert db.weights(A, B, "native")[0]["m"] == 0.2
    assert db.weights(A, C, "native")[0]["m"] == 0.7
    assert not db.weights(A, C, "naiba_visual")
    assert len(db.history(A)) == 2 and not db.history(C) and not db.history(B)
    assert not db.history(A, C) and not db.history(A, favorites=True)
    db.favorite("first", True)
    assert db.history(A, favorites=True)[0]["snapshot"]["rows"][0]["enabled"]
    with pytest.raises(ValueError):
        db.remember("first", C)
    with pytest.raises(ValueError):
        db.history(A[:12])


def test_inspect(tmp_path):
    p = tmp_path / "test.png"

    def inspect(**items):
        meta = PngInfo()
        for name, value in items.items():
            meta.add_text(name, json.dumps(value))
        Image.new("RGB", (2, 2)).save(p, pnginfo=meta)
        return proof.inspect_png(p.read_bytes())

    assert inspect()["level"] == "reference_only"
    r = record("test", B, 0.5)
    r.update(auto_collect=True, unknown="future")
    r["snapshot"]["rows"][0].update(
        costumes=["secret"],
        notes="secret",
        token="secret",
        trigger_words=["https://secret", "C:/secret"],
    )
    out = inspect(lr_atelier=r, workflow={"nodes": []})
    assert out["level"] == "restorable_combo" and out["unknown"]
    assert "secret" not in str(out) and "auto_collect" not in str(out)
    assert inspect(lr_atelier={"schema_version": 22})["level"] == "reference_only"


def test_rebind(tmp_path):
    p = tmp_path / "moved.png"
    p.write_bytes(b"abc")
    db = store.Archive(tmp_path)
    db.add(record("first", B, 0.2), "old.png", store.digest(p))
    db.rebind("first", tmp_path, "moved.png")
    p.write_bytes(b"changed")
    with pytest.raises(ValueError):
        db.rebind("first", tmp_path, "moved.png")
    with pytest.raises(ValueError):
        db.rebind("first", tmp_path, "../outside.png")


def test_prompt_cache_marker_is_not_a_workflow_input(tmp_path):
    node = {"class_type": "LoraReaderLoader", "inputs": {"snapshot": "{}"}}
    prompt = {"1": dict(node, is_changed=[float("nan")])}
    path = tmp_path / "cache.png"
    Image.new("RGB", (1, 1)).save(path, pnginfo=proof.metadata(prompt, {}, {}))
    with Image.open(path) as image:
        assert json.loads(image.info["prompt"]) == {"1": node}
    assert "is_changed" in prompt["1"]


def graph():
    def node(kind, **inputs):
        return {"class_type": kind, "inputs": inputs}

    return {
        "1": node("CheckpointLoaderSimple", ckpt_name="base"),
        "2": node("LoraReaderLoader", model=["1", 0], clip=["1", 1]),
        "3": node("CLIPTextEncode", clip=["2", 1], text=["2", 6]),
        "4": node("CLIPTextEncode", clip=["2", 1], text="manual"),
        "5": node("EmptyLatentImage", width=64, height=64, batch_size=1),
        "6": node(
            "KSampler",
            positive=["3", 0],
            negative=["4", 0],
            model=["2", 0],
            latent_image=["5", 0],
            seed=0,
        ),
        "7": node("VAEDecode", samples=["6", 0], vae=["1", 2]),
        "8": node("LRProof", images=["7", 0], take=["2", 8]),
        "9": node("LoraLoader", model=["2", 0], clip=["2", 1]),
    }


@pytest.mark.parametrize(
    ("node", "port", "link"),
    [
        ("6", "model", ["9", 0]),
        ("4", "clip", ["9", 1]),
        ("8", "take", ["2", 7]),
        ("7", "vae", ["9", 2]),
        ("6", "seed", ["9", 0]),
    ],
)
def test_provenance(node, port, link):
    prompt = graph()
    assert proof.provenance(prompt, "8", "2")[1]["seed"] == 0
    prompt[node]["inputs"][port] = link
    with pytest.raises(ValueError):
        proof.provenance(prompt, "8", "2")


def test_handle_rejects_changed_or_expired(tmp_path, monkeypatch):
    path = tmp_path / "output.png"
    path.write_bytes(b"original")
    handle = store.issue({"proof_id": "id"}, path, store.digest(path))
    assert proof.resolve_proof(handle)[0]["proof_id"] == "id"
    path.write_bytes(b"changed")
    with pytest.raises(ValueError, match="变化"):
        proof.resolve_proof(handle)
    monkeypatch.setattr(store.time, "monotonic", lambda: float("inf"))
    with pytest.raises(ValueError, match="失效"):
        proof.resolve_proof(handle)


def test_flat_text_never_has_layers(tmp_path):
    file = tmp_path / "flat.png"
    meta = PngInfo()
    meta.add_text("parameters", "<lora:test.safetensors:0.45>")
    Image.new("RGB", (1, 1)).save(file, pnginfo=meta)
    parsed = proof.inspect_png(file.read_bytes())
    assert parsed["level"] == "restorable_combo" and not parsed["layered"]


def test_costume_words_without_wardrobe():
    source = record("one", A, 0.3)
    row = source["snapshot"]["rows"][0]
    row.update(costume={"prompt": ["dress", "silk"], "private": "notes"})
    result = proof.project(source)
    assert result["snapshot"]["rows"][0]["costume"] == {"prompt": ["dress", "silk"]}


def test_partial_and_duplicate_results_never_count_as_usage(tmp_path):
    db = store.Archive(tmp_path)
    first = record("one", A, 0.3)
    db.add(dict(first, scope="partial"), "partial.png", C)
    assert not db.history(A)
    db.add(dict(first, proof_id="two"), "original.png", B)
    db.add(dict(first, proof_id="duplicate"), "second.png", B)
    assert [r["proof_id"] for r in db.history(A)] == ["two"]
    db.enabled(False)
    assert not store.Archive(tmp_path).enabled()


def test_history_partner_and_immutable_weight_source(tmp_path):
    db = store.Archive(tmp_path)
    joined = record("joined", B, 0.6)
    joined["applied_rows"].append(dict(joined["applied_rows"][0], sha256=C))
    db.add(joined, "joined.png", A)
    db.add(record("solo", None, 0.5), "solo.png", B)
    assert [r["proof_id"] for r in db.history(A, C)] == ["joined"]
    with pytest.raises(ValueError):
        db.remember("solo", A)


def test_copy_has_no_authorization_or_secondary_snapshot():
    doc = record("one", B, 0.3)["snapshot"]
    workflow = {
        "extra": {"auto_collect": True},
        "nodes": [
            {
                "type": "LoraReaderLoader",
                "widgets_values_named": {"snapshot": "foreign"},
                "widgets_values": ["foreign"],
            }
        ],
    }
    copy = proof.workflow_copy(workflow, doc)
    assert "foreign" not in str(copy) and "auto_collect" not in str(copy)
    assert json.loads(copy["nodes"][0]["widgets_values"][0]) == doc


def read_png(tmp_path, **fields):
    path = tmp_path / "import.png"
    meta = PngInfo()
    for key, value in fields.items():
        meta.add_text(key, json.dumps(value))
    Image.new("RGB", (1, 1)).save(path, pnginfo=meta)
    return proof.inspect_png(path.read_bytes())


@pytest.mark.parametrize("entry", ["prompt", "lr_atelier", "both"])
def test_curve_never_becomes_constant(tmp_path, entry):
    take = record("one", B, 0.6)
    snapshot = take["snapshot"]
    snapshot["engine"] = "naiba_visual"
    snapshot["rows"][0]["strength_schedule"] = [0.2, 0.8]
    prompt = {
        "1": {
            "class_type": "LoraReaderLoader",
            "inputs": {"snapshot": json.dumps(snapshot)},
        }
    }
    if entry == "both":
        snapshot["rows"][0].pop("strength_schedule")
    parsed = read_png(
        tmp_path,
        prompt=prompt if entry != "lr_atelier" else {},
        lr_atelier=take if entry != "prompt" else {},
    )
    assert parsed["level"] == "reference_only"
    assert "曲线" in str(parsed["unknown"])


@pytest.mark.parametrize("separator", [",", "，", "。", ":", ";", '"', "["])
def test_portable_text_boundaries(tmp_path, separator):
    take = record("one", B, 0.6)
    text = "landscape" + separator + "/private/example.png"
    take.update(resolved_positive=text, word_sources={text: []})
    take["snapshot"]["scene"] = text
    take["snapshot"]["rows"][0].update(trigger_words=[text], costume={"prompt": text})
    record_out = proof.freeze(take, {}, "8")
    prompt = {"1": {"inputs": {"text": text}}}
    meta = proof.metadata(prompt, {"workflow": {"title": text}}, record_out)
    path = tmp_path / "privacy.png"
    Image.new("RGB", (1, 1)).save(path, pnginfo=meta)
    with Image.open(path) as image:
        assert "/private/" not in image.info["lr_atelier"]
        assert json.loads(image.info["prompt"]) == prompt
        assert json.loads(image.info["workflow"])["title"] == text
    assert proof.public("styles/ink.safetensors")


def proof_graph():
    flow = json.loads(
        (Path(__file__).parents[1] / "workflows/native_minimal.json").read_text()
    )
    loader, base, pos, neg, latent, sampler, _, output = flow["nodes"]
    take = record("one", B, 0.6)
    take.update(
        node_id="1",
        output_node_id="8",
        take_id="take",
        take_version=1,
        ckpt_name="base",
        resolved_positive="sky",
        resolved_negative="blur",
        sampling={
            "seed": 42,
            "steps": 2,
            "cfg": 2,
            "sampler_name": "euler",
            "scheduler": "normal",
            "denoise": 1,
            "width": 64,
            "height": 64,
            "batch_size": 1,
        },
    )
    loader["widgets_values"] = [json.dumps(take["snapshot"])]
    base["widgets_values"] = ["base"]
    pos["widgets_values"] = ["sky"]
    neg["widgets_values"] = ["blur"]
    latent["widgets_values"] = [64, 64, 1]
    sampler["widgets_values"] = [42, "fixed", 2, 2, "euler", "normal", 1]
    output["type"] = "LRProof"
    output["inputs"].insert(1, {"name": "take", "type": "LR_TAKE", "link": 12})
    loader["outputs"][8]["links"] = [12]
    flow["links"].append([12, 1, 8, 8, 1, "LR_TAKE"])
    flow["last_link_id"] = 12
    prompt = {}
    for node in flow["nodes"]:
        inputs = {}
        values = iter(node.get("widgets_values") or [])
        for port in node["inputs"]:
            if port["link"]:
                _, src, slot, *_ = flow["links"][port["link"] - 1]
                inputs[port["name"]] = [str(src), slot]
            elif port.get("widget"):
                inputs[port["name"]] = next(values)
                if port["name"] == "seed":
                    next(values)
        prompt[str(node["id"])] = {"class_type": node["type"], "inputs": inputs}
    prompt["1"]["inputs"]["snapshot"] = loader["widgets_values"][0]
    return {"prompt": prompt, "workflow": flow, "lr_atelier": take}


@pytest.mark.parametrize("named", [True, False])
@pytest.mark.parametrize(
    ("index", "slot", "value", "field"),
    [
        (5, 0, 999, "seed"),
        (1, 0, "other", "ckpt_name"),
        (2, 0, "mist", "text"),
        (3, 0, "clear", "text"),
        (4, 1, 512, "height"),
        (5, 5, "simple", "scheduler"),
    ],
)
def test_copy_checks_actual_widgets(tmp_path, index, slot, value, field, named):
    fields = proof_graph()
    node = fields["workflow"]["nodes"][index]
    if named:
        node["widgets_values_named"] = {field: node["widgets_values"][slot]}
    assert read_png(tmp_path, **fields)["level"] == "recoverable_workflow"
    node["widgets_values"][slot] = value
    out = read_png(tmp_path, **fields)
    assert out["level"] == "restorable_combo" and "workflow" not in out
    assert field in str(out["unknown"])


@pytest.mark.parametrize(
    "folder",
    ["Style (XL)/", "[SDXL]/", "styles-v2-/", "0/中文 +#%/", "[SDXL]\\", "1.2.3.4/"],
)
def test_portable_path_round_trip(tmp_path, monkeypatch, folder):
    fields = proof_graph()
    take = fields["lr_atelier"]
    name = folder + "Amber.safetensors"
    ckpt = folder + "base.safetensors"
    rel = name.replace("\\", "/")
    words = r"banxia \(series\)\, hi"
    take.update(
        engine_version="1.2.3.4",
        warnings=[name + ": disabled"],
        word_sources={words: []},
        resolved_trigger_words=words,
    )
    costume = {"source_name": name, "prompt": [words], "source_sha256": C}
    row = take["snapshot"]["rows"][0]
    actual = take["applied_rows"][0]
    row.update(
        name=name,
        reader_rel_path=rel,
        trigger_words=[words],
        copied_costume=costume,
        costume=costume,
    )
    actual.update(
        name=name, reader_rel_path=rel, costume_source=costume, emits_words=[words]
    )
    prompt = fields["prompt"]
    for key, field, value in [
        ("1", "snapshot", json.dumps(take["snapshot"])),
        ("2", "ckpt_name", ckpt),
    ]:
        prompt[key]["inputs"][field] = value
        fields["workflow"]["nodes"][int(key) - 1]["widgets_values"][0] = value
    monkeypatch.setattr(proof, "checkpoint_sha", lambda _: B)
    frozen = proof.freeze(take, prompt, "8")
    assert frozen["scope"] == "verified"
    assert frozen["ckpt_name"] == ckpt
    assert frozen["engine_version"] == "1.2.3.4"
    assert frozen["word_sources"] == {words: []}
    assert frozen["warnings"] == take["warnings"]
    assert frozen["snapshot"]["rows"][0] == row
    assert frozen["applied_rows"][0]["name"] == name
    assert frozen["applied_rows"][0]["reader_rel_path"] == rel
    assert frozen["applied_rows"][0]["costume_source"]["source_name"] == name
    assert frozen["applied_rows"][0]["emits_words"] == [words]
    fields["lr_atelier"] = frozen
    parsed = read_png(tmp_path, **fields)
    assert parsed["level"] == "recoverable_workflow", parsed["unknown"]
    db = store.Archive(tmp_path)
    db.add(frozen, "result.png", B)
    assert db.history(A)[0]["applied_rows"][0]["name"] == name
    assert (
        proof.flat_rows(
            {
                "1": {
                    "class_type": "LoraLoader",
                    "inputs": {
                        "lora_name": name,
                        "strength_model": 1,
                        "strength_clip": 1,
                    },
                }
            },
            None,
        )[0]["name"]
        == name
    )


@pytest.mark.parametrize(
    "name",
    [
        "/private/x",
        "D:/private/x",
        r"\\host\share\x",
        "../x",
        "a//x",
        "CON/x",
        "https://host/x",
        "a\x00x",
        None,
        "",
    ],
)
def test_invalid_paths_never_leave_half_rows(tmp_path, monkeypatch, name):
    f = proof_graph()
    take = f["lr_atelier"]
    take["snapshot"].update(
        scene="clouds", rows=[dict(take["snapshot"]["rows"][0], name=name)]
    )
    take["applied_rows"][0]["name"] = name
    take["ckpt_name"] = name
    f["prompt"]["2"]["inputs"]["ckpt_name"] = name
    monkeypatch.setattr(
        proof, "checkpoint_sha", lambda _: pytest.fail("unsafe path lookup")
    )
    frozen = proof.freeze(take, f["prompt"], "8")
    assert frozen["scope"] == "partial"
    assert not frozen["snapshot"]["rows"] and not frozen["applied_rows"]
    assert "ckpt_name" not in frozen
    assert {"snapshot_rows", "applied_rows", "ckpt_name"} <= set(
        frozen["incomplete_fields"]
    )
    for source in (take, frozen):
        out = read_png(tmp_path, lr_atelier=source)
        assert out["level"] == "reference_only" and "路径" in str(out["unknown"])


def test_incomplete_rows_and_text(tmp_path, monkeypatch):
    f = proof_graph()
    take = f["lr_atelier"]
    take["snapshot"]["rows"][1]["row_id"] = " "
    take["snapshot"]["scene"] = "sky,/private/test"
    take["applied_rows"].append({"row_id": "broken"})
    take["applied_rows"][0]["reader_rel_path"] = r"bad\path"
    take["warnings"] = ["[SDXL]/a: token=private"]
    f["prompt"]["3"]["inputs"]["text"] = r"sky,\Users\private"
    monkeypatch.setattr(proof, "checkpoint_sha", lambda _: B)
    frozen = proof.freeze(take, f["prompt"], "8")
    assert frozen["scope"] == "partial" and "private" not in str(frozen)
    assert {
        "snapshot_rows",
        "applied_rows",
        "scene",
        "resolved_positive",
        "reader_rel_path",
    } <= set(frozen["incomplete_fields"])
    assert len(frozen["applied_rows"]) == len(frozen["snapshot"]["rows"]) == 1
    out = read_png(tmp_path, lr_atelier=frozen)
    assert out["level"] == "restorable_combo" and "snapshot_rows" in out["unknown"]
    db = store.Archive(tmp_path)
    db.add(frozen, "test.png", C)
    assert not db.history(A)


def test_flat_invalid_paths_reported(tmp_path):
    out = read_png(
        tmp_path,
        prompt={
            "1": {
                "class_type": "LoraLoader",
                "inputs": {
                    "lora_name": "../bad.safetensors",
                    "strength_model": 1,
                    "strength_clip": 1,
                },
            }
        },
    )
    assert out["level"] == "reference_only" and "路径" in str(out["unknown"])


def test_structured_fields_are_typed():
    take = record("one", B, 0.5)
    take.update(
        ckpt_sha256="short",
        engine_version="1.2.3.4",
        sampling={"seed": "18446744073709551615", "cfg": float("inf")},
    )
    row = take["snapshot"]["rows"][0]
    row.update(sha256="short", locked="false", strength_model=float("nan"))
    projected = proof.project(take)
    assert projected["engine_version"] == "1.2.3.4"
    assert projected["sampling"] == {"seed": "18446744073709551615"}
    assert "ckpt_sha256" not in projected
    assert (
        not {"sha256", "locked", "strength_model"}
        & projected["snapshot"]["rows"][0].keys()
    )


def test_legacy_empty_projection_with_prompt_rows_is_not_a_combo(tmp_path):
    fields = proof_graph()
    fields["lr_atelier"]["snapshot"].update(rows=[], scene="clouds")
    fields["lr_atelier"]["applied_rows"] = []
    out = read_png(tmp_path, **fields)
    assert out["level"] == "reference_only" and "路径" in str(out["unknown"])


def test_missing_digest_survives_second_projection():
    take = record("one", B, 0.5)
    take["applied_rows"][0]["sha256"] = "short"
    result = proof.project(proof.project(take))
    assert "sha256" in result["incomplete_fields"]


@pytest.mark.parametrize(
    "text",
    [
        r"view,\\net\share",
        r"view,\Users\demo",
        r"view,C:\data",
        "https://example.org",
        "localhost",
        "127.0.0.1",
        "token=secret",
        "Bearer secret",
    ],
)
def test_sensitive_prose_is_not_a_registered_path(text):
    take = record("one", B, 0.5)
    take.update(external_scene_in=text, resolved_negative=text, word_sources={text: []})
    take["snapshot"]["rows"][0].update(
        copied_costume={"name": text, "prompt": [text]}, extra_triggers=[text]
    )
    result = proof.project(take)
    assert text not in json.dumps(result, ensure_ascii=False)
    assert {
        "external_scene_in",
        "resolved_negative",
        "word_sources",
        "extra_triggers",
        "name",
        "prompt",
    } <= set(result["incomplete_fields"])


def test_warning_path_exception_is_for_registered_rows_only():
    take = record("one", B, 0.6)
    take["warnings"] = ["landscape,/private/x: failed", "token=private/dir: disabled"]
    assert "private" not in str(proof.project(take))


def test_missing_execution_digest_is_not_indexed(monkeypatch, tmp_path):
    f = proof_graph()
    take = f["lr_atelier"]
    del take["applied_rows"][0]["sha256"]
    monkeypatch.setattr(proof, "checkpoint_sha", lambda _: B)
    frozen = proof.freeze(take, f["prompt"], "8")
    assert frozen["scope"] == "partial"
    db = store.Archive(tmp_path)
    db.add(frozen, "result.png", C)
    assert not db.history(A)
