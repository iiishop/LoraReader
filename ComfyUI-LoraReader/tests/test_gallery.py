import importlib.util
import io
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

spec = importlib.util.spec_from_file_location(
    "gallery", Path(__file__).parents[1] / "gallery.py"
)
gallery = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gallery)


def test_registered_only(tmp_path, monkeypatch):
    root = tmp_path / "models"
    root.mkdir()
    names = [
        "A +%#.safetensors",
        "child/A +%#.safetensors",
        "missing.safetensors",
        "../outside.safetensors",
        "/outside.safetensors",
        "C:/x",
        "a//b",
        "a\\b",
        "a/./b",
        "link.safetensors",
        "B.safetensors",
        "B.1.safetensors",
    ]
    (root / "child").mkdir()
    (tmp_path / "outside.safetensors").touch()
    (root / "link.safetensors").symlink_to(tmp_path / "outside.safetensors")
    for name in [*names[:2], *names[-2:]]:
        (root / name).touch()
    for i, name in enumerate(names[:2]):
        Image.new("RGB", (1200, 800), ("red", "blue")[i]).save(
            (root / name).with_suffix(".png")
        )
    Image.new("RGB", (10, 10)).save(root / "B.1.png")
    monkeypatch.setitem(
        sys.modules,
        "folder_paths",
        SimpleNamespace(
            get_folder_paths=lambda _: [str(root)],
            get_filename_list=lambda _: names,
            get_full_path=lambda _, name: (
                str(root / name) if (root / name).is_file() else None
            ),
        ),
    )
    entries, items = gallery._scan()
    assert [item["name"] for item in items] == [*names[:2], *names[-2:]]
    assert [item["images"] for item in items] == [1, 1, 0, 0]
    for i, item in enumerate(items[:2]):
        key = item["key"]
        image = Image.open(io.BytesIO(gallery._thumbnail(key, entries[key], 0)))
        assert max(image.size) == 640
        assert image.getpixel((0, 0))[2 * i] > 250
        (root / item["name"]).write_bytes(b"changed")
        assert gallery._thumbnail(key, entries[key], 0) is None


def test_guard():
    request = SimpleNamespace(scheme="http", host="localhost", headers={})
    web = SimpleNamespace(HTTPForbidden=PermissionError)
    gallery._guard(request, web)
    for headers in [
        {"Origin": "http://localhost.evil"},
        {"Sec-Fetch-Site": "cross-site"},
        {"Origin": "null"},
    ]:
        request.headers = headers
        with pytest.raises(PermissionError):
            gallery._guard(request, web)
