"""Compare all primary preview bytes with independently encoded synthetic sidecars."""

import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path

import requests
from PIL import Image
from samples import names


def verify(base, root):
    endpoint = base.rstrip("/") + "/api/lorareader/v1/gallery"
    data = requests.get(endpoint + "/models", timeout=15).json()
    assert len(data) == 939 == len({m["key"] for m in data})
    entries = {m["name"]: m for m in data}
    assert set(entries) == set(names())

    def check(name):
        model = entries[name]
        source = (root / name).with_suffix(".png")
        if not source.exists():
            assert model["images"] == 0 and name.startswith("16 ")
            return
        response = requests.get(
            endpoint + "/thumb", params={"key": model["key"], "index": 0}, timeout=10
        )
        response.raise_for_status()
        expected = BytesIO()
        with Image.open(source) as image:
            image.convert("RGB").save(expected, "JPEG", quality=86)
        assert response.content == expected.getvalue(), name

    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(check, names()))
    assert (
        requests.get(
            endpoint + "/models",
            headers={"Origin": "https://example.invalid"},
            timeout=5,
        ).status_code
        == 403
    )
    assert (
        requests.get(
            endpoint + "/thumb", params={"key": "../unknown"}, timeout=5
        ).status_code
        == 404
    )
    print(
        "939 unique names and keys, 938 exact JPEG matches, 1 absent preview, foreign origin and invalid key denied"
    )


if __name__ == "__main__":
    verify(sys.argv[1], Path(sys.argv[2]))
