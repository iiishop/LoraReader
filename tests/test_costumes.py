import json

import pytest
from test_library import image, model, scan

from lora_reader import create_app

pytest_plugins = ("test_library",)


def legacy(name):
    return f"/preview?path=old&file={name}"


def outfit(*refs, cover=0):
    return {
        "name": "冬",
        "prompt": "(coat:1.3)",
        "previews": list(refs),
        "main_preview_index": cover,
    }


def seed(root, entries):
    side = root / "fox.json"
    record = json.loads(side.read_text())
    record.update(costumes=entries, notes="冬: coat\n冬: scarf")
    side.write_text(json.dumps(record))
    return side


def versions(c):
    return {
        p["filename"]: p["image_id"] for p in c.get("/previews?name=fox").json["items"]
    }


def patch(c, old, new, snapshot=None):
    return c.post(
        "/api/update-config",
        json={
            "lora_name": "fox",
            "preview_versions": versions(c) if snapshot is None else snapshot,
            "expected": {"costumes": old},
            "config": {"costumes": new},
        },
    )


def test_round_trip(library):
    root, state, c = library
    first = dict(outfit(), source="manual", custom={"id": 1}, is_default=True)
    old = [first, dict(outfit("fox_9.png", "../bad.png"), is_auto_detected=True)]
    side = seed(root, old)
    before = side.read_bytes()
    assert scan(c)[0]["config"]["costumes"] == old
    assert side.read_bytes() == before
    (root / "fox.png").write_bytes(b"original")
    new = [dict(old[1], previews=[legacy("fox.png")]), dict(first, prompt="edited")]
    assert patch(c, old, new).status_code == 200
    assert patch(c, old, []).status_code == 409
    new[0]["previews"] = ["fox.png"]
    config = scan(create_app(state).test_client())[0]["config"]
    assert config["costumes"] == new
    assert config["notes"] == "冬: coat\n冬: scarf"
    assert (config["activation_text"], config["preferred_weight"], config["extra"]) == (
        "old",
        0.7,
        42,
    )
    assert patch(c, new, []).status_code == 200
    assert (root / "fox.png").read_bytes() == b"original"


@pytest.mark.parametrize(
    "invalid",
    [
        None,
        {},
        [None],
        [{}],
        [dict(outfit(), prompt=7)],
        [dict(outfit(), previews="fox.png")],
        [outfit(1)],
        [outfit(cover=True)],
        [outfit(cover=1)],
        *[
            [outfit(ref)]
            for ref in (
                "../fox.png",
                r"dir\fox.png",
                "fox_1.png",
                "fox_2.webp",
                "fox.json",
                legacy("..%2Ffox.png"),
                legacy("fox.png&file=fox.png"),
                "https://example.org/fox.png",
            )
        ],
    ],
)
def test_invalid_write(library, invalid):
    root, _, c = library
    model(root / "fox_1.safetensors")
    (root / "fox_1.png").touch()
    (root / "fox.png").touch()
    before = (root / "fox.json").read_bytes()
    assert patch(c, None, invalid).status_code == 422
    assert (root / "fox.json").read_bytes() == before


def test_swap_move(library):
    root, state, c = library
    (root / "fox.png").write_bytes(b"A")
    (root / "fox_2.webp").write_bytes(b"B")
    side = seed(root, [outfit(legacy("fox.png"), "fox_2.webp", cover=1)])
    assert (
        c.post("/swap-preview", json={"name": "fox", "preview_index": 1}).status_code
        == 200
    )
    assert json.loads(side.read_text())["costumes"] == [
        outfit("fox_2.png", "fox.webp", cover=1)
    ]
    seed(root, [dict(outfit(legacy("fox_2.png"), legacy("fox.webp")), extra=42)])
    assert (
        c.post(
            "/move-lora",
            json={"sourcePath": "", "targetPath": "dst", "loraName": "fox"},
        ).status_code
        == 200
    )
    assert scan(create_app(state).test_client())[0]["config"]["costumes"] == [
        dict(outfit("fox_2.png", "fox.webp"), extra=42)
    ]
    assert (root / "dst/fox_2.png").read_bytes() == b"A"
    assert (root / "dst/fox.webp").read_bytes() == b"B"


def test_delete_recovery(library, monkeypatch):
    root, state, c = library
    for name in ("fox.png", "fox_1.png", "fox_2.png"):
        (root / name).touch()
    side = seed(
        root,
        [
            outfit(legacy("fox.png"), "fox_1.png", "fox_2.png", cover=1),
            outfit("fox.png"),
        ],
    )
    item = c.get("/previews?name=fox").json["items"][0]
    body = dict(item, rel_path="fox.safetensors")
    assert (
        c.delete("/preview", json=dict(body, confirmation="stale")).status_code == 409
    )
    original = type(side).replace

    def interrupt(path, target):
        if target == side:
            raise OSError("interrupted sidecar write")
        return original(path, target)

    with monkeypatch.context() as m:
        m.setattr(type(side), "replace", interrupt)
        assert c.delete("/preview", json=body).status_code == 500
    assert scan(create_app(state).test_client())[0]["config"]["costumes"] == [
        outfit("fox_1.png", "fox_2.png"),
        outfit(),
    ]
    assert not (root / "fox.png").exists()
    assert not (state / "pending.json").exists()


def test_manual_and_delete(library):
    root, state, c = library
    (root / "fox.png").write_bytes(b"keep")
    (root / "fox_1.png").write_bytes(b"remove")
    entry = dict(outfit("fox.png", "fox_1.png", cover=1), custom=42)
    assert patch(c, None, [entry]).status_code == 200
    item = c.get("/previews?name=fox").json["items"][1]
    body = dict(item, rel_path="fox.safetensors")
    assert c.delete("/preview", json=body).status_code == 200
    assert scan(create_app(state).test_client())[0]["config"]["costumes"] == [
        dict(outfit("fox.png"), custom=42)
    ]
    assert (root / "fox.png").read_bytes() == b"keep"
    assert not (root / "fox_1.png").exists()


def test_recovery_does_not_delete_replacement(library, monkeypatch):
    root, state, c = library
    path = root / "fox.png"
    path.write_bytes(b"confirmed")
    seed(root, [outfit(path.name)])
    item = c.get("/previews?name=fox").json["items"][0]
    body = dict(item, rel_path="fox.safetensors")
    original = type(path).unlink

    def interrupt(target, **kwargs):
        if target == path:
            raise OSError("interrupted delete")
        return original(target, **kwargs)

    with monkeypatch.context() as m:
        m.setattr(type(path), "unlink", interrupt)
        assert c.delete("/preview", json=body).status_code == 500
    path.write_bytes(b"replacement")
    assert create_app(state).test_client().get("/scan-all-loras").status_code == 409
    assert path.read_bytes() == b"replacement"
    assert (state / "pending.json").exists()


@pytest.mark.parametrize("suffix", ["png", "PNG"])
def test_reserved_upload(library, suffix):
    root, _, c = library
    side = seed(root, [outfit("fox.png", legacy("fox_1%2E" + suffix)), outfit()])
    before = side.read_bytes()
    data = image("PNG", parameters="new")
    original = data.getvalue()
    response = c.post(
        "/api/upload-preview", data={"file": (data, "upload.png"), "lora_name": "fox"}
    )
    assert response.json["filename"] == "fox_2.png"
    assert response.json["image_id"] == versions(c)["fox_2.png"]
    assert (root / "fox_2.png").read_bytes() == original
    assert side.read_bytes() == before
    assert not (root / "fox.png").exists() and not (root / "fox_1.png").exists()


def test_stale_costume_selection(library):
    root, _, c = library
    side = seed(root, [outfit()])
    before = side.read_bytes()
    (root / "fox.png").write_bytes(b"first")
    (root / "fox_1.png").write_bytes(b"selected")
    original = versions(c)
    new = [outfit("fox_1.png")]
    assert patch(c, [outfit()], new, {}).status_code == 400
    assert (
        c.post("/swap-preview", json={"name": "fox", "preview_index": 1}).status_code
        == 200
    )
    assert patch(c, [outfit()], new, original).status_code == 409
    assert side.read_bytes() == before
    stale = versions(c)
    item = c.get("/previews?name=fox").json["items"][1]
    assert (
        c.delete("/preview", json=dict(item, rel_path="fox.safetensors")).status_code
        == 200
    )
    response = c.post(
        "/upload-preview",
        data={
            "lora_name": "fox",
            "file": (image("PNG", parameters="replacement"), "new.png"),
        },
    )
    assert response.json["filename"] == "fox_1.png"
    assert patch(c, [outfit()], new, stale).status_code == 409
    assert side.read_bytes() == before
    assert patch(c, [outfit()], new).status_code == 200


@pytest.mark.parametrize("primary,secondary", [("png", "webp"), ("webp", "png")])
@pytest.mark.parametrize("target", ["main", "other"])
@pytest.mark.parametrize("spelling", ["plain", "legacy", "mixed"])
def test_swap_reserved_slot(library, primary, secondary, target, spelling):
    root, state, c = library
    (root / f"fox.{primary}").write_bytes(b"A")
    b = root / f"fox_1.{secondary}"
    b.write_bytes(b"B")
    missing = f"fox.{secondary}" if target == "main" else f"fox_1.{primary}"
    if spelling == "legacy":
        missing = legacy(missing)
    if spelling == "mixed":
        missing = legacy(missing.upper())
    seed(root, [outfit(missing), outfit(b.name)])

    def contents():
        return {p.name: p.read_bytes() for p in root.iterdir() if p.is_file()}

    before = contents()
    reply = c.post("/api/swap-preview", json={"name": "fox", "preview_index": 1})
    assert (
        reply.status_code == 409
        and reply.json["error"] == "Costume preview name conflict"
    )
    assert contents() == before
    assert not (state / "pending.json").exists()


@pytest.mark.parametrize("extension", ["webp", "png"])
def test_swap_unrelated_slot(library, extension):
    root, _, c = library
    (root / "fox.png").write_bytes(b"A")
    other = root / f"fox_1.{extension}"
    other.write_bytes(b"B")
    side = seed(root, [outfit("fox_8.webp"), outfit(other.name)])
    assert (
        c.post(
            "/api/swap-preview", json={"name": "fox", "preview_index": 1}
        ).status_code
        == 200
    )
    assert (root / f"fox.{extension}").read_bytes() == b"B"
    assert (root / "fox_1.png").read_bytes() == b"A"
    assert json.loads(side.read_text())["costumes"] == [
        outfit("fox_8.webp"),
        outfit(f"fox.{extension}"),
    ]


def test_existing_destination_precedes_reserved_slot(library):
    root, _, c = library
    for name in ("fox.png", "fox.webp", "fox_1.webp"):
        (root / name).write_bytes(name.encode())
    seed(root, [outfit("fox.webp"), outfit("fox_1.png")])
    reply = c.post("/api/swap-preview", json={"name": "fox", "preview_index": 2})
    assert reply.status_code == 409 and reply.json["error"] == "Destination exists"
    assert (root / "fox.webp").read_bytes() == b"fox.webp"


def test_detail_snapshot(library):
    root, _, c = library
    rows = [outfit(legacy("fox.png"))]
    side = seed(root, rows)
    before = side.read_bytes()

    def snapshot():
        return c.get("/api/previews?name=fox").json

    empty = snapshot()
    assert empty["items"] == [] and empty["has_config"]
    assert empty["config"]["costumes"] == rows
    assert empty["config"]["activation_text"] == "old"
    assert empty["config"]["preferred_weight"] == 0.7
    (root / "fox.png").write_bytes(b"picture")
    assert snapshot()["items"][0]["filename"] == "fox.png"
    assert side.read_bytes() == before
    side.write_text("{")
    assert snapshot()["config"] == {"error": "invalid_sidecar"}
    side.unlink()
    assert not snapshot()["has_config"]
    side.symlink_to(root / "fox.png")
    assert c.head("/api/previews?name=fox").status_code == 200
    ignored = snapshot()
    assert not ignored["has_config"] and "error" not in ignored["config"]
    assert "activation_text" in ignored["config"]


@pytest.mark.parametrize("cover", ["fox_1.png", "fox_005.webp", "fox_0.png"])
def test_upload_keeps_numbered_cover(library, cover):
    root, _, c = library
    (root / cover).write_bytes(b"cover")
    (root / "fox_9.png").write_bytes(b"later")
    before = c.get("/previews?name=fox").json["items"][0]
    assert before["filename"] == cover
    for i in range(2):
        result = c.post(
            "/api/upload-preview",
            data={
                "lora_name": "fox",
                "file": (image("PNG", parameters=str(i)), "new.png"),
            },
        )
        assert result.status_code == 200
        items = c.get("/previews?name=fox").json["items"]
        assert len(items) == i + 3
        assert (
            items[0]["filename"] == cover and items[0]["image_id"] == before["image_id"]
        )
        assert (
            items[0]["url"]
            == scan(c)[0]["covers"][0] + "&image_id=" + before["image_id"]
        )


@pytest.mark.parametrize(
    "stem,encoded",
    [("a+b", "a+b"), ("a+b", "a%2Bb"), ("a b", "a+b"), ("a+b c", "a%2Bb+c")],
)
def test_legacy_plus_write_and_swap(library, stem, encoded):
    root, _, c = library
    model(root / (stem + ".safetensors"))
    main = stem + ".png"
    alt = stem + "_1.png"
    (root / main).write_bytes(b"cover")
    (root / alt).write_bytes(b"second")
    side = root / (stem + ".json")
    row = outfit(legacy(encoded + ".png"))
    versions = {
        p["filename"]: p["image_id"]
        for p in c.get("/previews", query_string={"name": stem}).json["items"]
    }

    def write(entry):
        return c.post(
            "/api/update-config",
            json={
                "lora_name": stem,
                "expected": {"costumes": None},
                "preview_versions": versions,
                "config": {"costumes": [entry]},
            },
        )

    for bad in (
        "..%2F" + encoded + ".png",
        encoded + ".png&file=" + encoded + ".png",
        "fox.png",
    ):
        assert write(outfit(legacy(bad))).status_code == 422
    assert write(row).status_code == 200
    assert json.loads(side.read_text())["costumes"] == [outfit(main)]
    side.write_text(json.dumps({"costumes": [row]}))
    assert (
        c.post("/api/swap-preview", json={"name": stem, "preview_index": 1}).status_code
        == 200
    )
    assert json.loads(side.read_text())["costumes"] == [outfit(alt)]
    assert (root / alt).read_bytes() == b"cover"


def test_legacy_plus_missing_slot(library):
    root, _, c = library
    model(root / "a+b.safetensors")
    (root / "a+b.json").write_text(
        json.dumps({"costumes": [outfit(legacy("a+b.png"))]})
    )
    result = c.post(
        "/api/upload-preview",
        data={"lora_name": "a+b", "file": (image("PNG", parameters="new"), "new.png")},
    )
    assert result.json["filename"] == "a+b_1.png"
    assert not (root / "a+b.png").exists()
