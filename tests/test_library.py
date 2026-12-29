import json

import pytest

from lora_reader import create_app
from lora_reader.safetensors_meta import identify, read_header


def model(path, meta=None, key="lora_unet_double_blocks_1"):
    header = json.dumps(
        {
            "__metadata__": meta or {},
            key: {
                "dtype": "F32",
                "shape": [1],
                "data_offsets": [0, 4],
            },
        }
    ).encode()
    header += b" " * (-len(header) % 8)
    path.write_bytes(len(header).to_bytes(8, "little") + header + bytes(4))


@pytest.fixture
def library(tmp_path):
    root = tmp_path / "library"
    root.mkdir()
    (root / "dst").mkdir()
    model(root / "fox.safetensors")
    (root / "fox.json").write_text(
        json.dumps(
            {
                "activation text": "old",
                "civitai_link": "example",
                "preferred weight": 0.7,
                "extra": 42,
            }
        )
    )
    state = tmp_path / "state"
    c = create_app(state).test_client()
    assert c.post("/config", json={"lora_path": str(root)}).status_code == 200
    return root, state, c


def scan(c, **args):
    response = c.get("/scan-all-loras", query_string=args)
    assert response.status_code == 200
    return response.json["lora_files"]


def test_legacy_rebuild(library, monkeypatch):
    root, state, c = library
    from lora_reader import index

    item = scan(c)[0]
    assert item["config"]["activation_text"] == "old"
    recipe = root / "LoraCombine/legacy"
    recipe.mkdir(parents=True)
    (recipe / "config.json").write_text(
        json.dumps(
            {
                "id": "legacy",
                "name": "set",
                "loras": [
                    {
                        "name": item["name"],
                        "relative_path": "",
                        "base_name": "fox.",
                        "weight": 0.4,
                    }
                ],
            }
        )
    )
    side = root / "fox.json"
    side.write_text(side.read_text().replace("old", "new"))
    with monkeypatch.context() as m:
        m.setattr(index, "read_header", lambda p: pytest.fail("cache miss"))
        assert scan(c, q="new")[0]["config"]["activation_text"] == "new"
        assert scan(c, q="old") == []
    assert (
        c.post(
            "/update-config",
            json={"path": "/", "lora_name": "fox.", "config": {"notes": "ok"}},
        ).status_code
        == 200
    )
    assert json.loads(side.read_text())["extra"] == 42
    assert (
        c.post("/lora-click", json={"lora_name": item["name"]}).json["global_clicks"]
        == 1
    )
    assert (
        c.post(
            "/move-lora",
            json={"sourcePath": "/", "targetPath": "dst", "loraName": "fox."},
        ).status_code
        == 200
    )
    assert (
        json.loads((recipe / "config.json").read_text())["loras"][0]["relative_path"]
        == "dst"
    )
    db = next(state.glob("*.sqlite"))
    db.write_bytes(b"invalid index")
    client = create_app(state).test_client()
    moved = scan(client, q="example")[0]
    assert moved["global_clicks"] == 1 and moved["relative_path"] == "dst"
    combo = client.get("/lora-combinations").json[0]
    assert combo["loras"][0]["weight"] == 0.4 and combo["activation_text"] == "new"
    assert combo["loras"][0]["rel_path"] == "dst/fox.safetensors"


@pytest.mark.parametrize(
    "key,version,expected",
    [
        ("lora_unet_double_blocks_3", "", "Flux"),
        ("conditioner_embedders_1", "", "SDXL"),
        ("lora_unet_down_blocks_2", "ponyDiffusionV6XL", "Pony"),
        ("", "Illustrious-XL", "Illustrious"),
        ("", "NoobAI-XL", "NoobAI"),
        ("", "KREA2", "KREA2"),
        ("", "v1-5-pruned", "SD1.5"),
        ("joint_blocks.0", "", "SD3"),
        ("", "MOSS", "MOSS"),
        ("", "Qwen-Image", "Qwen"),
        ("", "Anima", "Anima"),
        ("diffusion_model.blocks.0.cross_attn.k_img", "", "Wan"),
        ("distilled_guidance_layer", "", "Chroma"),
        ("unet", "", "Unknown"),
    ],
)
def test_models(tmp_path, key, version, expected):
    path = tmp_path / "sample.safetensors"
    model(
        path,
        {"ss_sd_model_name": version, "ss_tag_frequency": "{}", "ss_steps": "123"},
        key or "tensor",
    )
    meta, keys, _ = read_header(path)
    assert meta["ss_steps"] == "123" and meta["ss_tag_frequency"] == "{}"
    result = identify(meta, keys)
    assert result["base_model"] == expected
    assert (
        bool(result["confidence"])
        == bool(result["model_info"])
        == (expected != "Unknown")
    )


@pytest.mark.parametrize(
    "body",
    [
        b"",
        (2**63).to_bytes(8, "little"),
        (20).to_bytes(8, "little") + b"{}",
        (2).to_bytes(8, "little") + b"[]",
    ],
)
def test_bad(tmp_path, body):
    p = tmp_path / "bad"
    p.write_bytes(body)
    with pytest.raises(ValueError):
        read_header(p)


def test_filters(library, monkeypatch):
    from lora_reader import index

    root, _state, c = library
    model(root / "dst/fox.safetensors")
    assert c.get("/health").json == {
        "base_models": {"Flux": 2},
        "duplicates": [["dst/fox.safetensors", "fox.safetensors"]],
        "missing_preview": ["dst/fox.safetensors", "fox.safetensors"],
        "missing_trigger": ["dst/fox.safetensors"],
        "missing_note": ["dst/fox.safetensors", "fox.safetensors"],
    }
    assert (
        len(scan(c, folder="dst", q="dst fox", base_model="Flux", has_trigger="0")) == 1
    )
    assert len(scan(c, q="am", has_preview=0)) == 1
    calls = []
    monkeypatch.setattr(
        index, "read_header", lambda p: calls.append(p) or read_header(p)
    )
    assert len(scan(c, force=1)) == len(calls) == 2
    (root / "fox.json").unlink()
    (root / "dst/fox.safetensors").unlink()
    assert scan(c, q="example") == []
    assert len(scan(c)) == 1


def image(fmt="PNG", **fields):
    from io import BytesIO

    from PIL import Image, PngImagePlugin

    out = BytesIO()
    pic = Image.new("RGB", (4, 4))
    if fmt == "PNG":
        text = PngImagePlugin.PngInfo()
        for k, v in fields.items():
            text.add_text(k, v)
        pic.save(out, fmt, pnginfo=text)
    else:
        exif = Image.Exif()
        exif[34665] = {37510: b"UNICODE\0" + fields["parameters"].encode("utf-16-be")}
        pic.save(out, fmt, exif=exif)
    out.seek(0)
    return out


@pytest.mark.parametrize("ext", ["png", "webp"])
def test_info(library, ext):
    _root, _, c = library
    raw = "fox\nNegative prompt: fog\nSteps: 20, Sampler: Euler, CFG scale: 5.5, Seed: 42, Model: sample"
    data = image(ext.upper(), parameters=raw)
    r = c.post(
        "/upload-preview", data={"file": (data, "test." + ext), "lora_name": "fox"}
    )
    assert r.status_code == 200
    info = c.get("/png-info?file=fox." + ext).json
    assert info == {
        "positive": "fox",
        "negative": "fog",
        "steps": 20,
        "sampler": "Euler",
        "cfg": 5.5,
        "seed": 42,
        "model": "sample",
        "raw": raw,
        "blocks": {"parameters": raw},
        "loras": [],
    }


def test_comfy_swap(library):
    root, _, c = library
    graph = {
        "1": {
            "class_type": "KSampler",
            "inputs": {
                "positive": ["2", 0],
                "negative": ["3", 0],
                "model": ["4", 0],
                "seed": 42,
                "sampler_name": "Euler",
                "steps": 25,
                "cfg": 4,
            },
        },
        "2": {"inputs": {"text": "fox"}},
        "3": {"inputs": {"text": "fog"}},
        "4": {"inputs": {"ckpt_name": "test"}},
    }
    (root / "fox.png").write_bytes(image().getvalue())
    (root / "fox_2.png").write_bytes(image(prompt=json.dumps(graph)).getvalue())
    (root / "fox_10.png").write_bytes(
        image(
            workflow=json.dumps(
                {
                    "nodes": [
                        {
                            "id": 1,
                            "type": "KSampler",
                            "widgets_values": [123, "fixed", 22, 4, "test"],
                        }
                    ]
                }
            )
        ).getvalue()
    )
    assert c.get("/png-info?file=fox_10.png").json["seed"] == 123
    assert len(c.get("/previews?name=fox.").json["previews"]) == 3
    assert (
        c.post(
            "/swap-preview", json={"lora_name": "fox", "preview_index": 1}
        ).status_code
        == 200
    )
    info = c.get("/png-info?file=fox.png").json
    assert [
        info[k]
        for k in ["positive", "negative", "steps", "cfg", "seed", "model", "sampler"]
    ] == ["fox", "fog", 25, 4, 42, "test", "Euler"]


def test_crud(library):
    root, _, c = library
    model(root / "cat.safetensors", {"modelspec.trigger_phrase": "cat, old"})
    data = c.post(
        "/lora-combinations",
        json={
            "name": "pair",
            "loras": [
                {"rel_path": "fox.safetensors", "weight": 0},
                {"rel_path": "cat.safetensors", "weight": -0.7},
            ],
        },
    ).json
    assert data["activation_text"] == "old, cat"
    key = data["id"]
    url = "/lora-combinations/" + key
    assert c.put(url, json={"name": "new"}).json["name"] == "new"
    assert [x["weight"] for x in c.get(url).json["loras"]] == [0, -0.7]
    r = c.post("/combination-preview/" + key, data={"file": (image(), "pic.png")})
    preview = r.json["preview_path"]
    assert c.get("/combination-previews/" + key).json["previews"] == [preview]
    assert c.get(preview).status_code == 200
    assert c.delete("/combination-preview/" + key + "/config.json").status_code == 403
    assert c.delete(preview).status_code == 400
    assert c.get(preview).status_code == 200
    second = c.post(
        "/combination-preview/" + key, data={"file": (image(), "second.png")}
    ).json["preview_path"]
    assert c.delete(preview).status_code == 200
    assert c.get(preview).status_code == 404
    assert c.delete(second).status_code == 400
    assert c.delete(url).status_code == 200 and c.get(url).status_code == 404


@pytest.mark.parametrize(
    "bad", ["../outside", "..\\outside", "/outside", "C:/outside", "escape"]
)
def test_boundary(library, bad):
    root, state, c = library
    outside = state.parent / "outside"
    outside.mkdir()
    (outside / "fox.png").write_bytes(image().getvalue())
    (root / "escape").symlink_to(outside, target_is_directory=True)
    for url in ["/folders", "/lora-files", "/preview", "/png-info", "/previews"]:
        assert (
            c.get(
                url, query_string={"path": bad, "file": "fox.png", "name": "fox"}
            ).status_code
            == 403
        )
    for url in ["/update-config", "/swap-preview", "/move-lora"]:
        assert (
            c.post(
                url,
                json={
                    "path": bad,
                    "lora_name": "fox",
                    "sourcePath": "/",
                    "targetPath": bad,
                    "loraName": "fox",
                },
            ).status_code
            == 403
        )
    assert (
        c.post(
            "/upload-preview",
            data={"path": bad, "lora_name": "fox", "file": (image(), "x.png")},
        ).status_code
        == 403
    )
    assert c.get("/preview?file=fox.json").status_code == 403
    assert (
        c.post(
            "/config",
            json={"lora_path": str(outside)},
            headers={"Origin": "https://example.org"},
        ).status_code
        == 403
    )
    assert len(scan(c)) == 1


def test_links(library):
    root, state, c = library
    key = c.post("/lora-combinations", json={"loras": []}).json["id"]
    link = root / "LoraCombine" / key / "preview.png"
    link.symlink_to(root / "fox.json")
    assert c.delete("/combination-preview/" + key + "/preview.png").status_code == 403
    assert c.delete("/lora-combinations/" + key).status_code == 409
    (root / "fox.json").unlink()
    (root / "fox.json").symlink_to(state / "config.json")
    assert (
        c.post("/update-config", json={"lora_name": "fox", "config": {}}).status_code
        == 403
    )
    assert scan(c)[0]["has_config"] is False


def test_recovery(library, monkeypatch):
    from pathlib import Path

    root, state, c = library
    data = {"sourcePath": "/", "targetPath": "dst", "loraName": "fox"}
    conflict = root / "dst/fox.json"
    conflict.write_text("{}")
    assert c.post("/move-lora", json=data).status_code == 409
    conflict.unlink()
    original = Path.rename

    def interrupt(p, target):
        if p.name == "fox.json":
            raise OSError("interrupted")
        return original(p, target)

    with monkeypatch.context() as m:
        m.setattr(Path, "rename", interrupt)
        assert c.post("/move-lora", json=data).status_code == 500
    assert (state / "pending.json").exists()
    assert (
        scan(create_app(state).test_client())[0]["config"]["activation_text"] == "old"
    )
    assert conflict.exists() and not (state / "pending.json").exists()


def test_parallel_clicks(library):
    from concurrent.futures import ThreadPoolExecutor

    _, _state, c = library

    def increment(i):
        return (
            c.application.test_client()
            .post(
                "/lora-click",
                json={"lora_name": "fox.safetensors", "search_term": "blue sky"},
            )
            .json["search_clicks"]
        )

    with ThreadPoolExecutor(4) as pool:
        assert sorted(pool.map(increment, range(10))) == list(range(1, 11))
    assert scan(c, search_term="blue-sky")[0]["search_clicks"] == 10


def test_mixed_preview_ownership(library):
    root, _, c = library
    model(root / "fox_1.safetensors")
    for name in ["fox.png", "fox_1.png", "foxes.png"]:
        (root / name).write_bytes(image().getvalue())
    (root / "fox_2.webp").write_bytes(image("WEBP", parameters="test").getvalue())
    assert (
        c.post(
            "/swap-preview", json={"lora_name": "fox", "preview_index": 1}
        ).status_code
        == 200
    )
    assert (root / "fox.webp").exists() and (root / "fox_2.png").exists()
    assert (
        c.post(
            "/move-lora",
            json={"sourcePath": "/", "targetPath": "dst", "loraName": "fox"},
        ).status_code
        == 200
    )
    assert (root / "fox_1.png").exists() and (root / "foxes.png").exists()
    assert (root / "dst/fox.webp").read_bytes()[:4] == b"RIFF"


def test_duplicate_names(library):
    root, _, c = library
    other = root / "second"
    other.mkdir()
    model(other / "fox.safetensors")
    key = c.post("/lora-combinations", json={"name": "pair", "loras": scan(c)}).json[
        "id"
    ]
    assert (
        c.post(
            "/move-lora",
            json={"sourcePath": "/", "targetPath": "dst", "loraName": "fox"},
        ).status_code
        == 200
    )
    assert {
        i["relative_path"] for i in c.get("/lora-combinations/" + key).json["loras"]
    } == {"second", "dst"}


def test_trigger_fingerprint():
    assert (
        identify(
            {
                "ss_base_model_version": "sdxl_base_v1-0",
                "ss_training_comment": "trained using Pony",
            },
            [],
        )["base_model"]
        == "Pony"
    )
    assert (
        identify(
            {}, ["lora_unet_down_blocks_2_attentions_0", "lora_unet_down_blocks_3"]
        )["base_model"]
        == "SD1.5"
    )
    assert (
        identify({}, ["lora_te_text_model_encoder_layers_0_self_attn_q_proj"])[
            "base_model"
        ]
        == "SD1.5"
    )


def test_header_io_limit(tmp_path, monkeypatch):
    from io import BytesIO
    from pathlib import Path

    from lora_reader.safetensors_meta import MAX_HEADER

    path = tmp_path / "sample.safetensors"
    model(path)
    body = path.read_bytes()
    reads = []

    class Reader(BytesIO):
        def read(self, n=-1):
            reads.append(n)
            return super().read(n)

    with path.open("wb") as f:
        f.truncate(MAX_HEADER + 100)
    monkeypatch.setattr(Path, "open", lambda *args: Reader(body))
    read_header(path)
    assert reads == [8, len(body) - 12]
    reads.clear()
    body = (MAX_HEADER + 1).to_bytes(8, "little")
    with pytest.raises(ValueError):
        read_header(path)
    assert reads == [8]


def test_legacy_counts_and_order(library):
    root, state, c = library
    (state / "clicks.json").write_text('{"fox.safetensors":7}')
    model(root / "ant.safetensors", {"ss_training_comment": "longer"})
    assert scan(c, sort="clicks")[0]["name"] == "fox.safetensors"
    assert scan(c, sort="name")[0]["name"] == "ant.safetensors"
    assert scan(c, sort="size")[0]["name"] == "ant.safetensors"
    assert (
        c.post("/lora-click", json={"lora_name": "fox.safetensors"}).json[
            "global_clicks"
        ]
        == 8
    )


@pytest.mark.parametrize(
    "endpoint",
    [
        "/lora-combinations",
        "/lora-combinations/{key}",
        "/combination-previews/{key}",
        "/combination-preview/{key}/preview.png",
        "/previews?name=fox",
        "/config",
    ],
)
def test_head_is_read_only(library, endpoint):
    _, state, c = library
    key = c.post("/lora-combinations", json={"loras": []}).json["id"]
    c.post("/combination-preview/" + key, data={"file": (image(), "pic.png")})
    url = endpoint.format(key=key)
    before = c.get(url)
    assert before.status_code == 200

    def snapshot():
        return {
            p: (p.stat().st_mtime_ns, p.read_bytes())
            for p in state.parent.rglob("*")
            if p.is_file() and p.suffix != ".lock"
        }

    original = snapshot()
    response = c.head(url)
    assert response.status_code == 200 and response.data == b""
    assert snapshot() == original
    assert c.get(url).data == before.data


@pytest.mark.parametrize("moving", ["fox", "fox_1"])
def test_move_rejects_preview_reassignment(library, moving):
    root, state, c = library
    # fox owns the numbered picture at root. Moving either model
    # into the other's directory would assign the picture to fox_1.
    model(root / "dst/fox_1.safetensors")
    (root / "fox_1.png").write_bytes(image().getvalue())
    c.post("/lora-combinations", json={"loras": scan(c)})

    def snapshot():
        return {p: p.read_bytes() for p in root.rglob("*") if p.is_file()}

    before = snapshot()
    response = c.post(
        "/move-lora",
        json={
            "sourcePath": "/" if moving == "fox" else "dst",
            "targetPath": "dst" if moving == "fox" else "/",
            "loraName": moving,
        },
    )
    assert response.status_code == 409
    assert snapshot() == before
    assert not (state / "pending.json").exists()


def preview_snapshot(c, path=""):
    result = c.get("/previews", query_string={"path": path, "name": "fox"})
    assert result.status_code == 200
    return result.json


def deletion(snapshot, i=0):
    item = snapshot["items"][i]
    return {
        "rel_path": snapshot["rel_path"],
        "filename": item["filename"],
        "confirmation": item["confirmation"],
    }


def test_delete_preview_to_empty(library):
    root, state, c = library
    model(root / "fox_1.safetensors")
    for name in ("fox.png", "fox_1.png", "fox_2.webp"):
        (root / name).write_bytes(
            image(
                "WEBP" if name.endswith("webp") else "PNG", parameters=name
            ).getvalue()
        )
    assert scan(c, has_preview=1)
    snapshot = preview_snapshot(c)
    assert snapshot["rel_path"] == "fox.safetensors"
    assert [p["filename"] for p in snapshot["items"]] == ["fox.png", "fox_2.webp"]
    first = deletion(snapshot)
    assert (
        c.delete("/preview", json={**first, "filename": "fox_1.png"}).status_code == 409
    )
    assert (
        c.delete("/preview", json={**first, "filename": "../fox.png"}).status_code
        == 403
    )
    assert c.delete("/preview", json={"filename": "fox.png"}).status_code == 400
    assert c.delete("/preview", json=first).status_code == 200
    assert c.delete("/preview", json=first).status_code == 409
    assert not (root / "fox.png").exists()
    last = deletion(preview_snapshot(c))
    assert last["filename"] == "fox_2.webp"
    assert c.delete("/preview", json=last).status_code == 200
    assert preview_snapshot(c)["previews"] == []
    assert (root / "fox_1.png").exists() and (root / "fox.json").exists()
    missing = scan(create_app(state).test_client(), has_preview=0)
    assert [row["rel_path"] for row in missing] == ["fox.safetensors"]
    assert missing[0]["preview_path"] is None


def test_delete_preview_stale_swap(library):
    root, _, c = library
    for i, name in enumerate(("fox.png", "fox_1.png", "fox_2.png")):
        (root / name).write_bytes(image(parameters=str(i)).getvalue())
    before = preview_snapshot(c)
    assert (
        c.post(
            "/swap-preview", json={"lora_name": "fox", "preview_index": 1}
        ).status_code
        == 200
    )
    for i in range(3):
        assert c.delete("/preview", json=deletion(before, i)).status_code == 409
    after = preview_snapshot(c)
    assert after["items"][0]["image_id"] == before["items"][1]["image_id"]
    assert c.get(before["items"][0]["url"]).status_code == 409
    assert c.get(after["items"][0]["url"]).data == image(parameters="1").getvalue()
    assert len(after["items"]) == 3


def test_delete_preview_library_and_model(library):
    root, state, c = library
    other = create_app(state).test_client()
    model(root / "dst/fox.safetensors")
    for folder in (root, root / "dst"):
        (folder / "fox.png").write_bytes(image().getvalue())
    old = deletion(preview_snapshot(c))
    child = deletion(preview_snapshot(c, "dst"))
    assert (
        c.delete("/preview", json={**old, "rel_path": child["rel_path"]}).status_code
        == 409
    )
    for folder in (root / "dst", root):
        assert other.post("/config", json={"lora_path": str(folder)}).status_code == 200
        assert c.delete("/preview", json=old).status_code == 409
    assert (root / "fox.png").exists() and (root / "dst/fox.png").exists()
    assert (
        c.delete("/preview", json=deletion(preview_snapshot(c, "dst"))).status_code
        == 200
    )


def test_delete_preview_same_name_rewrite(library):
    import os

    root, _, c = library
    target = root / "fox.png"
    target.write_bytes(image(parameters="a").getvalue())
    old = deletion(preview_snapshot(c))
    stat = target.stat()
    target.write_bytes(image(parameters="b").getvalue())
    os.utime(target, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    assert c.delete("/preview", json=old).status_code == 409
    assert target.read_bytes() == image(parameters="b").getvalue()


def test_preview_legacy_library_scan(library):
    root, state, c = library
    config = state / "config.json"
    legacy = json.dumps({"lora_path": str(root)})
    config.write_text(legacy)
    library_id = c.get("/config").json["library_id"]
    assert library_id and library_id != str(root)
    for endpoint in ("/scan-all-loras?force=1", "/lora-files"):
        result = c.get(endpoint).json
        assert result["library_id"] == library_id == preview_snapshot(c)["library_id"]
        assert len(result["lora_files"]) == 1
    assert config.read_text() == legacy


def test_delete_preview_concurrent(library):
    from concurrent.futures import ThreadPoolExecutor

    root, state, c = library
    (root / "fox.png").write_bytes(image().getvalue())
    (root / "fox_1.png").write_bytes(image().getvalue())
    body = deletion(preview_snapshot(c))

    def submit(_):
        client = create_app(state).test_client()
        return client.delete("/preview", json=body).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(submit, range(2))) == [200, 409]
    assert deletion(preview_snapshot(c))["filename"] == "fox_1.png"


def test_gallery_scope(library):
    root, _, client = library
    old = client.get("/config").json["library_id"]
    other = root / "dst"
    model(other / "fox.safetensors")
    client.post("/config", json={"lora_path": str(other)})
    data = {"lora_name": "fox", "config": {"notes": "wrong library"}}
    response = client.post("/update-config", headers={"X-Library-Id": old}, json=data)
    assert response.status_code == 409
    assert not (other / "fox.json").exists()
    assert (
        client.get("/api/scan-all-loras").json["lora_files"][0]["name"]
        == "fox.safetensors"
    )


def test_stale_primary_selection(library):
    root, _, c = library
    (root / "fox.png").write_bytes(image().getvalue())
    (root / "fox_1.png").write_bytes(image(parameters="second").getvalue())
    item = c.get("/api/previews?name=fox").json["items"][1]
    original = (root / "fox.png").read_bytes()
    (root / "fox_1.png").write_bytes(image(parameters="replacement").getvalue())
    response = c.post(
        "/api/swap-preview",
        json={
            "lora_name": "fox",
            "preview_index": 1,
            "confirmation": item["confirmation"],
        },
    )
    assert response.status_code == 409
    assert (root / "fox.png").read_bytes() == original


def test_swap_missing_index_with_and_without_snapshot(library):
    root, _, client = library
    for name in ["fox.png", "fox_1.png"]:
        (root / name).write_bytes(image().getvalue())
    token = client.get("/api/previews?name=fox").json["items"][1]["confirmation"]
    (root / "fox_1.png").unlink()
    data = {"lora_name": "fox", "preview_index": 1}
    assert client.post("/api/swap-preview", json=data).status_code == 400
    data["confirmation"] = token
    assert client.post("/api/swap-preview", json=data).status_code == 409
    for invalid in (-1, None, "1", True):
        data["preview_index"] = invalid
        assert client.post("/api/swap-preview", json=data).status_code == 400


def test_recipe_roundtrip(library):
    root, _, c = library
    model(root / "dst/fox.safetensors")
    path = root / "LoraCombine/old/config.json"
    path.parent.mkdir(parents=True)
    original = {
        "id": "old",
        "name": "旧组合",
        "extension": {"version": 7},
        "positive_prompt": "  old,  原文\r\n",
        "negative_prompt": "  blur ",
        "note": "备注",
        "activation_text": "historic",
        "loras": [
            {"name": "fox.safetensors", "relative_path": "", "config": {"extra": 2}},
            {
                "name": "fox.safetensors",
                "relative_path": "dst",
                "weight": "-2.00",
                "custom": [1],
            },
            {"rel_path": "gone.safetensors", "weight": None, "custom": 3},
        ],
    }
    path.write_text(json.dumps(original))
    url = "/api/lora-combinations/old"
    headers = {"X-Library-Id": c.get("/config").json["library_id"]}
    view = c.get(url, headers=headers).json
    a, b, d = view["loras"]
    assert "weight" not in a and b["weight"] == "-2.00" and d["missing"]
    assert a["rel_path"] == "fox.safetensors" and b["rel_path"] == "dst/fox.safetensors"
    assert c.put(url, json=view, headers=headers).status_code == 200
    assert json.loads(path.read_text()) == original
    view = c.get(url, headers=headers).json
    view["loras"] = [{"rel_path": b["rel_path"], "weight": 0.55}, a, d]
    assert c.put(url, json=view, headers=headers).status_code == 200
    x, y, z = original["loras"]
    original["loras"] = [dict(y, weight=0.55), x, z]
    assert json.loads(path.read_text()) == original


def test_recipe_conflicts(library):
    root, state, c = library
    other = create_app(state).test_client()
    headers = {"X-Library-Id": c.get("/config").json["library_id"]}
    base = "/api/lora-combinations"
    data = {"name": "pair", "loras": [{"rel_path": "fox.safetensors", "weight": 0.8}]}
    recipe = c.post(base, json=data, headers=headers).json
    key = recipe["id"]
    url = base + "/" + key
    preview = "/api/combination-preview/" + key
    stale = dict(headers, **{"If-Match": recipe["revision"]})
    assert other.put(url, json={"name": "new"}, headers=stale).status_code == 200
    assert c.put(url, json=recipe, headers=headers).status_code == 409
    assert c.delete(url, headers=stale).status_code == 409
    assert (
        c.post(preview, headers=stale, data={"file": (image(), "one.png")}).status_code
        == 409
    )
    current = c.get(url, headers=headers).json
    assert current["name"] == "new"
    first = c.post(
        preview + "?revision=" + current["revision"],
        headers=headers,
        data={"file": (image(), "one.png")},
    ).json
    second = other.post(
        preview + "?revision=" + first["revision"],
        headers=headers,
        data={"file": (image(), "two.png")},
    ).json
    target = "/api" + first["preview_path"]
    assert (
        c.get(target + "?revision=" + first["revision"], headers=headers).status_code
        == 409
    )
    assert (
        c.get(target + "?revision=" + second["revision"], headers=headers).status_code
        == 200
    )
    assert c.delete(target, headers=headers).status_code == 409
    assert (
        c.delete(target + "?revision=" + first["revision"], headers=headers).status_code
        == 409
    )
    assert (
        c.delete(
            target + "?revision=" + second["revision"], headers=headers
        ).status_code
        == 200
    )
    other.post("/config", json={"lora_path": str(root)})
    assert c.post(base, json=data, headers=headers).status_code == 409
    assert c.get("/api/health", headers=headers).status_code == 409


def test_diagnostic_blank_fields(library):
    root, _, c = library
    (root / "fox.json").write_text(
        json.dumps({"notes": "  ", "activation_text": [" ", ""]})
    )
    result = c.get("/api/health").json
    assert result["missing_note"] == result["missing_trigger"] == ["fox.safetensors"]
    (root / "fox.json").write_text(
        json.dumps({"notes": "ok", "activation_text": [" ", "fox"]})
    )
    result = c.get("/api/health").json
    assert result["missing_note"] == result["missing_trigger"] == []


def test_recipe_unqualified_name_needs_relink(library):
    root, _, c = library
    model(root / "dst/fox.safetensors")
    path = root / "LoraCombine/pair/config.json"
    path.parent.mkdir(parents=True)
    raw = {"loras": [{"name": "fox.safetensors", "legacy": 12}]}
    path.write_text(json.dumps(raw))
    url = "/api/lora-combinations/pair"
    headers = {"X-Library-Id": c.get("/config").json["library_id"]}
    view = c.get(url, headers=headers).json
    assert view["loras"][0]["missing"]
    view["loras"] = [
        {"source_index": 0, "rel_path": "dst/fox.safetensors", "weight": 0.7}
    ]
    saved = c.put(url, json=view, headers=headers).json
    assert saved["loras"][0]["legacy"] == 12
    assert saved["loras"][0]["relative_path"] == "dst"
    assert "missing" not in saved["loras"][0]


def test_recipe_parallel_edit(library):
    from concurrent.futures import ThreadPoolExecutor

    _, state, c = library
    headers = {"X-Library-Id": c.get("/config").json["library_id"]}
    url = "/api/lora-combinations"
    saved = c.post(
        url,
        headers=headers,
        json={
            "name": "first",
            "loras": [{"rel_path": "fox.safetensors", "weight": 0.8}],
        },
    ).json

    def edit(name):
        client = create_app(state).test_client()
        return client.put(
            url + "/" + saved["id"],
            headers=headers,
            json={"name": name, "revision": saved["revision"]},
        ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(edit, ["one", "two"])) == [200, 409]


def test_config_compares_only_edited_fields_under_library_lock(library):
    root, _, client = library

    def patch(values, expected):
        return client.post(
            "/api/update-config",
            json={"lora_name": "fox", "config": values, "expected": expected},
        ).status_code

    assert patch({"notes": "first"}, {"notes": None}) == 200
    assert patch({"preferred_weight": 0.9}, {"preferred_weight": 0.7}) == 200
    assert (
        patch(
            {"activation_text": "kept", "notes": "second"},
            {"activation_text": "old", "notes": None},
        )
        == 409
    )
    assert patch({"notes": "second"}, {}) == 400
    record = json.loads((root / "fox.json").read_text())
    assert (
        record["notes"],
        record["activation text"],
        record["preferred weight"],
        record["extra"],
    ) == ("first", "old", 0.9, 42)
    model(root / "fox.safetensors", {"ss_trigger_words": "header"})
    (root / "fox.json").write_text("{}")
    assert patch({"activation_text": "updated"}, {"activation_text": "header"}) == 200
    assert patch({"activation_text": "stale"}, {"activation_text": "header"}) == 409


@pytest.mark.parametrize(
    ("value", "missing"),
    [
        (" , ， , \n ", True),
        ([" ", ""], True),
        (r"\,", False),
        ("(,，)", False),
        (["red, blue"], False),
    ],
)
def test_trigger_presence_matches_editor(library, value, missing):
    root, _, client = library
    (root / "fox.json").write_text(json.dumps({"activation text": value}))
    assert bool(client.get("/api/health").json["missing_trigger"]) == missing
    assert bool(scan(client, has_trigger="0")) == missing


@pytest.mark.parametrize("folder", [None, "dst"])
def test_parallel_scan(library, monkeypatch, folder):
    from threading import Barrier, current_thread

    from lora_reader import index

    root, _, c = library
    if folder:
        (root / "fox.safetensors").rename(root / "dst/fox.safetensors")
    (root / "dst/bad.safetensors").write_bytes(b"bad")
    (root / "dst/bad.json").write_text("{")
    gate = Barrier(2, timeout=3)
    workers = []

    def read(path):
        workers.append(current_thread())
        gate.wait()
        return read_header(path)

    monkeypatch.setattr(index, "read_header", read)
    url = "/lora-files?path=dst" if folder else "/scan-all-loras"
    response = c.get(url)
    assert response.status_code == 200
    bad, fox = response.json["lora_files"]
    assert bad["metadata"]["error"] == "invalid_header"
    assert bad["config"]["error"] == "invalid_sidecar"
    assert fox["name"] == "fox.safetensors"
    assert len(set(workers)) == 2 and all(not t.is_alive() for t in workers)
    monkeypatch.setattr(index, "read_header", lambda p: pytest.fail("cache miss"))
    assert c.get(url).json == response.json


def test_nested_sidecar_search_and_library_switch(library):
    root, _, c = library
    side = root / "fox.json"
    side.write_text(json.dumps({"items": [{"internalKey": ["violet"]}]}))
    assert len(scan(c, q="violet")) == 1
    assert scan(c, q="internalKey") == []
    side.write_text(json.dumps({"items": [{"internalKey": ["green"]}]}))
    assert scan(c, q="violet") == []
    assert len(scan(c, q="green")) == 1
    other = root.parent / "other"
    other.mkdir()
    model(other / "fox.safetensors")
    assert c.post("/config", json={"lora_path": str(other)}).status_code == 200
    assert scan(c, q="green") == []
    assert len(scan(c)) == 1


def test_scan_io_failure_preserves_index(library, monkeypatch):
    import sqlite3
    from contextlib import closing

    from lora_reader import index

    root, state, c = library
    scan(c)
    (root / "fox.safetensors").unlink()
    for name in ("a", "b"):
        model(root / f"{name}.safetensors")

    def fail(path):
        if path.stem == "b":
            raise OSError("read failed")
        return read_header(path)

    with monkeypatch.context() as m:
        m.setattr(index, "read_header", fail)
        with pytest.raises(OSError, match="read failed"):
            index.scan(root, state, {})
    with closing(sqlite3.connect(next(state.glob("*.sqlite")))) as db:
        assert db.execute("SELECT path FROM assets").fetchall() == [
            ("fox.safetensors",)
        ]
        assert db.execute("SELECT count(*) FROM search").fetchone() == (1,)
    assert [item["base_name"] for item in scan(c)] == ["a", "b"]
    assert scan(c, q="fox") == []


def test_single_io_job_skips_pool(library, monkeypatch):
    from lora_reader import index

    root, _, c = library
    monkeypatch.setattr(index, "ThreadPoolExecutor", lambda **kw: pytest.fail("pool"))
    scan(c)
    (root / "fox.json").unlink()
    model(root / "dst/second.safetensors")
    assert len(scan(c)) == 2
    assert len(scan(c)) == 2


def test_concurrent_refresh(library):
    from concurrent.futures import ThreadPoolExecutor

    root, _, c = library
    model(root / "dst/fox.safetensors")

    def refresh(_):
        with c.application.test_client() as client:
            return [item["rel_path"] for item in scan(client, force="1")]

    with ThreadPoolExecutor(max_workers=4) as pool:
        assert (
            list(pool.map(refresh, range(8)))
            == [["dst/fox.safetensors", "fox.safetensors"]] * 8
        )


@pytest.mark.parametrize("surrogate", [0xD800, 0xDFFF])
def test_invalid_nested_unicode_isolated_and_repaired(library, surrogate):
    root, _, c = library
    model(root / "other.safetensors")
    side = root / "other.json"
    side.write_text(json.dumps({"items": [{"label": "previous"}]}))
    assert len(scan(c, q="previous")) == 1

    broken = json.dumps({"items": [{"label": chr(surrogate)}]}).encode()
    side.write_bytes(broken)
    for url in (
        "/scan-all-loras",
        "/api/lora-files",
        "/api/health",
        "/api/lora-combinations",
    ):
        assert c.get(url).status_code == 200
    assert [item["base_name"] for item in scan(c, q="old")] == ["fox"]
    assert scan(c, q="other")[0]["config"] == {"error": "invalid_sidecar"}
    assert scan(c, q="previous") == []
    assert side.read_bytes() == broken

    label = "星空🦊"
    repaired = json.dumps({"items": [{"label": label}]}).encode()
    side.write_bytes(repaired)
    assert [item["base_name"] for item in scan(c, q=label)] == ["other"]
    assert scan(c, q="invalid_sidecar") == []
    assert scan(c, q="previous") == []
    assert side.read_bytes() == repaired


@pytest.mark.parametrize(
    "field", ["ss_training_comment", "modelspec.trigger_phrase", "ss_trigger_words"]
)
def test_header_unicode_isolation_and_repair(library, monkeypatch, field):
    from lora_reader import index

    root, _, c = library
    path = root / "other.safetensors"
    model(path, {field: "previous searchable phrase"})
    assert [item["base_name"] for item in scan(c, q="previous")] == ["other"]
    for value in (chr(0xD800), "星空🦊"):
        model(path, {field: value})
        original = path.read_bytes()
        for url in (
            "/scan-all-loras",
            "/api/lora-files",
            "/api/health",
            "/api/lora-combinations",
        ):
            assert c.get(url).status_code == 200
        with monkeypatch.context() as m:
            m.setattr(
                index, "read_header", lambda p: pytest.fail("unexpected hot read")
            )
            assert [item["base_name"] for item in scan(c, q="old")] == ["fox"]
            assert scan(c, q="previous") == []
            item = scan(c, q="other")[0]
            if value == "星空🦊":
                assert item["metadata"][field] == value
                assert [row["name"] for row in scan(c, q=value)] == [path.name]
            else:
                assert item["metadata"]["error"] == "invalid_header"
                assert not item["header_hash"]
        assert path.read_bytes() == original


def test_legacy_cache_with_invalid_trigger(library, monkeypatch):
    import sqlite3
    from contextlib import closing

    from lora_reader import index

    root, state, c = library
    # A legacy scan could cache a bad trigger masked by the sidecar.
    model(root / "fox.safetensors", {"modelspec.trigger_phrase": chr(0xDFFF)})
    scan(c)
    with closing(sqlite3.connect(next(state.glob("*.sqlite")))) as db, db:
        db.execute(
            "UPDATE assets SET meta=?, digest='legacy'",
            (
                json.dumps(
                    {"modelspec.trigger_phrase": chr(0xDFFF), **identify({}, [])}
                ),
            ),
        )
    monkeypatch.setattr(
        index, "read_header", lambda p: pytest.fail("unexpected hot read")
    )
    assert scan(c, q="old")[0]["metadata"]["error"] == "invalid_header"
    with closing(sqlite3.connect(next(state.glob("*.sqlite")))) as db:
        raw, digest = db.execute("SELECT meta, digest FROM assets").fetchone()
        assert json.loads(raw)["error"] == "invalid_header"
        assert digest == ""
    (root / "fox.json").unlink()
    assert scan(c)[0]["metadata"]["error"] == "invalid_header"
    assert scan(c, q="old") == []


def test_config_conditional_switch(tmp_path):
    client = create_app(tmp_path / "state").test_client()
    target = {"lora_path": str(tmp_path)}
    first = client.post("/config", json={**target, "expected_library_id": ""})
    assert first.status_code == 200
    expected = first.json["library_id"]
    state_id = first.json["state_id"]
    assert state_id and first.json["library_seq"] == 1
    assert client.get("/config").json["library_seq"] == 1
    assert client.get("/config").json["state_id"] == state_id
    # An explicit selection remains unconditional and rotates the ID even
    # when selecting the same directory.
    replay = client.post("/config", json=target)
    assert replay.status_code == 200
    assert replay.json["library_id"] != expected
    assert replay.json["state_id"] == state_id
    assert replay.json["library_seq"] == 2
    for stale in ("", expected):
        result = client.post("/config", json={**target, "expected_library_id": stale})
        assert result.status_code == 409
        assert result.json == {"error": "Library changed"}
    assert client.get("/config").json["library_seq"] == 2
    matched = client.post(
        "/config", json={**target, "expected_library_id": replay.json["library_id"]}
    )
    assert matched.status_code == 200
    assert matched.json["library_id"] != replay.json["library_id"]
    assert matched.json["state_id"] == state_id
    assert matched.json["library_seq"] == 3


def test_config_stale_switch_has_no_side_effects(library):
    root, state, client = library
    before = client.get("/config").json
    config = (state / "config.json").read_bytes()
    pending = state / "pending.json"
    pending.write_bytes(b"unreadable")
    for target in (root / "dst", root / "missing"):
        response = client.post(
            "/api/config",
            json={"lora_path": str(target), "expected_library_id": "stale"},
        )
        assert response.status_code == 409
        assert response.json == {"error": "Library changed"}
    assert pending.read_bytes() == b"unreadable"
    assert (state / "config.json").read_bytes() == config
    assert client.get("/config").json == before


@pytest.mark.parametrize("invalid", [None, False, 0, [], {}])
def test_config_rejects_non_string_preconditions(library, invalid):
    root, _, client = library
    before = client.get("/config").json
    for path, expected in [(str(root), invalid), (invalid, "stale")]:
        result = client.post(
            "/config", json={"lora_path": path, "expected_library_id": expected}
        )
        assert result.status_code == 400
    assert client.get("/config").json == before


def test_scan_stats_only_models_and_builds_each_cover_once(library, monkeypatch):
    from pathlib import Path

    from lora_reader import index

    root, _, client = library
    (root / "unrelated.bin").touch()
    (root / "fox.png").touch()
    (root / "fox_1.webp").touch()
    stat = Path.stat
    url = index.preview_url
    calls = []

    def track(path, *args, **kwargs):
        assert path.name != "unrelated.bin"
        return stat(path, *args, **kwargs)

    monkeypatch.setattr(Path, "stat", track)
    monkeypatch.setattr(
        index,
        "preview_url",
        lambda folder, name: calls.append(name) or url(folder, name),
    )
    item = scan(client)[0]
    assert calls == ["fox.png", "fox_1.webp"]
    assert item["preview_path"] == item["covers"][0]
    (root / "fox.png").unlink()
    assert scan(client)[0]["covers"] == item["covers"][1:]


def test_scan_sidecar_same_signature(library):
    import os

    root, _, client = library
    side = root / "fox.json"
    original = side.stat()
    assert len(scan(client, q="old")) == 1
    side.write_bytes(side.read_bytes().replace(b"old", b"new"))
    os.utime(side, ns=(original.st_atime_ns, original.st_mtime_ns))
    assert not scan(client, q="old")
    assert scan(client, q="new")[0]["config"]["activation_text"] == "new"


def test_scan_sidecar_link_swap(library, monkeypatch):
    from lora_reader import index

    root, state, _ = library
    original = index.prepare_all

    def swap(jobs):
        side = root / "fox.json"
        side.unlink()
        side.symlink_to(state / "config.json")
        return original(jobs)

    monkeypatch.setattr(index, "prepare_all", swap)
    with pytest.raises(OSError):
        index.scan(root, state, {})


def test_scan_resolves_shared_sidecar_directory_once(library, monkeypatch):
    import os
    from pathlib import Path

    if os.open not in os.supports_dir_fd or not hasattr(os, "O_NOFOLLOW"):
        pytest.skip("No directory-relative open")
    root, _, client = library
    for i in range(10):
        model(root / f"{i}.safetensors")
        (root / f"{i}.json").write_text('{"notes": "sample"}')
    resolve = Path.resolve

    def check(path, *a, **kw):
        assert path.suffix != ".json"
        return resolve(path, *a, **kw)

    monkeypatch.setattr(Path, "resolve", check)
    assert len(scan(client, q="sample")) == 10


@pytest.mark.parametrize(
    "route", ["/scan-all-loras", "/lora-files", "/health", "/lora-combinations"]
)
@pytest.mark.parametrize("portable", [False, True])
def test_sidecar_removed_during_scan(library, monkeypatch, route, portable):
    import os
    import sqlite3
    from contextlib import closing

    from lora_reader import index

    root, state, client = library
    model(root / "fox.safetensors", {"ss_trigger_words": "headerword"})
    model(root / "other.safetensors")
    assert len(scan(client, q="old")) == 1
    original = index.prepare_all

    def remove_sidecar(jobs):
        (root / "fox.json").unlink()
        return original(jobs)

    if portable:
        monkeypatch.setattr(os, "supports_dir_fd", set())
    monkeypatch.setattr(index, "prepare_all", remove_sidecar)
    response = client.get(route)
    assert response.status_code == 200
    if route in ("/scan-all-loras", "/lora-files"):
        fox, other = response.json["lora_files"]
        assert not fox["has_config"]
        assert fox["config"] == {"activation_text": "headerword"}
        assert other["base_name"] == "other"
    # Inspect this transaction before a later scan could repair stale terms.
    with closing(sqlite3.connect(next(state.glob("*.sqlite")))) as db:
        assert db.execute(
            "SELECT count(*) FROM search WHERE search MATCH 'old'"
        ).fetchone() == (0,)
        assert db.execute(
            "SELECT path FROM assets JOIN search ON assets.rowid=search.rowid WHERE search MATCH 'headerword'"
        ).fetchall() == [("fox.safetensors",)]


def test_sidecar_permission_error_propagates(library, monkeypatch):
    from lora_reader import index

    root, state, _ = library

    def denied(*args):
        raise PermissionError("denied")

    monkeypatch.setattr(index, "read_sidecar", denied)
    with pytest.raises(PermissionError):
        index.scan(root, state, {})
