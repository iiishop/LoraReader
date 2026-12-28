import json

import pytest
from PIL import Image, PngImagePlugin

from lora_reader.png_info import info


def png(tmp_path, **fields):
    data = PngImagePlugin.PngInfo()
    for key, value in fields.items():
        data.add_text(key, value if isinstance(value, str) else json.dumps(value))
    path = tmp_path / "example.png"
    Image.new("RGB", (2, 2)).save(path, pnginfo=data)
    return info(path)


def entry(name, weight=None, clip=None, digest=None, source="comfyui"):
    return {
        "name": name,
        "weight": weight,
        "clip_weight": clip,
        "hash": digest,
        "source": source,
    }


def test_empty(tmp_path):
    assert png(tmp_path)["loras"] == []


def test_prompt_order_and_hash_join(tmp_path):
    raw = (
        r"<lora:dir\雪.9.SAFETENSORS:-.3:.8> <LORA:a/b.pt:bad> <lora:雪.9:1>"
        '\nNegative prompt: fog\nSteps: 7, Lora hashes: "B: ab12, x/y.ckpt: cd34", Seed: 8'
    )
    result = png(tmp_path, parameters=raw)
    assert result["raw"] == raw and result["seed"] == 8
    assert result["loras"] == [
        entry("雪.9", -0.3, 0.8, source="a1111_prompt"),
        entry("b", digest="ab12", source="a1111_prompt"),
        entry("y", digest="cd34", source="a1111_hashes"),
    ]


def test_only_hash(tmp_path):
    assert png(tmp_path, parameters='Lora hashes: "solo: 0012"')["loras"] == [
        entry("solo", digest="0012", source="a1111_hashes")
    ]


def test_webp_exif(tmp_path):
    path = tmp_path / "sample.webp"
    exif = Image.Exif()
    exif[37510] = b"ASCII\0\0\0<lora:odd-990:0>"
    Image.new("RGB", (2, 2)).save(path, exif=exif)
    assert info(path)["loras"] == [entry("odd-990", 0, source="a1111_prompt")]


def test_prompt_graph(tmp_path):
    graph = {
        "9": {
            "class_type": "LoraLoader",
            "inputs": {
                "lora_name": "a/u.pt",
                "strength_model": 0,
                "strength_clip": 0.8,
            },
        },
        "3": {
            "class_type": "Q_702",
            "inputs": {
                "model_str_3": -1,
                "lora_name_3": "n",
                "clip_str_3": ".1",
                "switch_2": "Off",
                "lora_name_2": "hidden",
                "lora_name_1": "m",
                "lora_wt_1": ".4",
                "lora_count": 3,
                "lora_name_4": "unused",
            },
        },
        "1": {
            "inputs": {
                "foo": {"on": True, "lora": "arc", "strength": "nan"},
                "bar": {"on": False, "lora": "hidden", "strength": 1},
            }
        },
        "4": {
            "class_type": "LoraLoaderModelOnly",
            "inputs": {"lora_name": "Z", "strength_model": 0.2},
        },
        "7": {
            "inputs": {"lora_name": "None", "lora_name_1": " ", "lora_name_2": ["8", 0]}
        },
    }
    assert png(tmp_path, prompt=graph)["loras"] == [
        entry("u", 0, 0.8),
        entry("m", 0.4),
        entry("n", -1, 0.1),
        entry("arc"),
        entry("Z", 0.2),
    ]


def test_workflow_widgets(tmp_path):
    nodes = [
        {"id": 1, "type": "KSampler", "widgets_values": [42, "fixed", 20]},
        {"id": 3, "type": "LoraLoader", "widgets_values": [r"foo\X.ckpt", 1, -1]},
        {"id": 5, "type": "LoraLoaderModelOnly", "widgets_values": ["Y", 0.3]},
        {
            "id": 6,
            "type": "CR LoRA Stack",
            "widgets_values": ["Off", "bad", 1, 1, "On", "Z", 0.8, 0.6],
        },
        {
            "id": 7,
            "type": "R91",
            "widgets_values": [
                {"on": True, "lora": "N", "strength": 0.5},
                {"on": False, "lora": "bad", "strength": 1},
            ],
        },
        {"id": 8, "type": "LoraLoader", "mode": 4, "widgets_values": ["bad", 1, 1]},
        {
            "id": 9,
            "type": "CheckpointLoaderSimple",
            "widgets_values": ["bad.safetensors", 1, 1],
        },
        {
            "id": 10,
            "type": "LoRA Stacker",
            "widgets_values": ["simple", 1, "A", 0.2, 1, 1, "bad", 1, 1, 1],
        },
    ]
    result = png(tmp_path, workflow={"nodes": nodes})
    assert result["seed"] == 42
    assert result["loras"] == [
        entry("X", 1, -1),
        entry("Y", 0.3),
        entry("Z", 0.8, 0.6),
        entry("N", 0.5),
        entry("A", 0.2),
    ]


@pytest.mark.parametrize("sampler", ["KSampler", "CustomSampler"])
def test_execution_without_lora_is_authoritative(tmp_path, sampler):
    prompt = {
        "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": "base"}},
        "2": {"class_type": sampler, "inputs": {"model": ["1", 0], "seed": 42}},
    }
    workflow = {
        "nodes": [
            {"id": 3, "type": "LoraLoader", "widgets_values": ["unused", 0.6, 1]},
            {"id": 2, "type": "KSampler", "widgets_values": [99, "fixed", 20]},
        ],
        "links": [],
    }
    result = png(tmp_path, prompt=prompt, workflow=workflow)
    assert result["loras"] == []
    assert result["seed"] == (42 if sampler == "KSampler" else 99)


@pytest.mark.parametrize(
    "fields",
    [
        {},
        {"prompt": "{"},
        {"prompt": {}},
        {"prompt": {"1": {"inputs": []}}},
    ],
)
def test_workflow_when_execution_unavailable(tmp_path, fields):
    workflow = {
        "nodes": [{"id": 3, "type": "LoraLoader", "widgets_values": ["active", 0.6, 1]}]
    }
    assert png(tmp_path, workflow=workflow, **fields)["loras"] == [
        entry("active", 0.6, 1)
    ]


def test_execution_prompt_preferred(tmp_path):
    prompt = {"1": {"inputs": {"lora_name": "active"}}}
    workflow = {
        "nodes": [{"id": 2, "type": "LoraLoader", "widgets_values": ["stale", 1, 1]}]
    }
    assert png(tmp_path, prompt=prompt, workflow=workflow)["loras"] == [entry("active")]


def test_named_widgets_and_advanced_slots(tmp_path):
    nodes = [
        {
            "id": 1,
            "type": "Arbitrary_45",
            "inputs": [
                {"name": key, "widget": {"name": key}}
                for key in ("strength_clip", "lora_name", "strength_model")
            ],
            "widgets_values": [0.2, "abc", 0.9],
        },
        {
            "id": 2,
            "type": "LoRA Stacker",
            "widgets_values": ["advanced", 1, "另", 1, 0.4, -0.1],
        },
        {
            "id": 3,
            "type": "Q",
            "widgets_values": {"switch_1": "Off", "lora_name_1": "bad"},
        },
        {"id": 4, "type": "Q", "inputs": {"enabled": False, "lora_name": "bad"}},
    ]
    assert png(tmp_path, workflow={"nodes": nodes})["loras"] == [
        entry("abc", 0.9, 0.2),
        entry("另", 0.4, -0.1),
    ]
