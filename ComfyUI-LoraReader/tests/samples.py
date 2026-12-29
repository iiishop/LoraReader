"""Synthetic registered names and color-coded previews for an isolated Comfy host."""

import json
import struct
from pathlib import Path

from PIL import Image, ImageDraw


def names():
    for i in range(939):
        if i < 17:
            yield f"{i:02} 画风 + #% 水彩.safetensors"
        else:
            category = ["画风", "光影", "细节"][i % 3]
            yield f"IL/{category}/{i // 30:02}/{'Aa' if i % 2 else 'aa'}中文 + #%{i % 30}.safetensors"


def color(i):
    return ((i * 41) % 256, (i * 79) % 256, (i * 17) % 256)


def generate(root):
    for i, name in enumerate(names()):
        file = root / name
        file.parent.mkdir(exist_ok=True, parents=True)
        header = json.dumps(
            {
                "__metadata__": {"example": str(i)},
                "example": {"dtype": "F32", "shape": [1], "data_offsets": [0, 4]},
            }
        ).encode()
        header += b" " * (-len(header) % 8)
        file.write_bytes(struct.pack("<Q", len(header)) + header + struct.pack("<f", i))
        if i == 16:
            continue
        img = Image.new("RGB", (380, 380), color(i))
        draw = ImageDraw.Draw(img)
        for layer in range(5):
            x = (i * 37 + layer * 71) % 380
            y = 130 + layer * 57
            draw.ellipse((x - 142, y - 70, x + 142, y + 120), fill=color(i + layer + 3))
        draw.text((8, 320), str(i).zfill(3), font_size=40)
        img.save(file.with_suffix(".png"))
        if i < 10:
            img.transpose(Image.Transpose.FLIP_TOP_BOTTOM).save(
                file.with_suffix(".preview.jpg")
            )


if __name__ == "__main__":
    import sys

    folder = Path(sys.argv[1])
    if any(folder.rglob("*.safetensors")):
        raise SystemExit("Use an empty fixture directory")
    generate(folder)
