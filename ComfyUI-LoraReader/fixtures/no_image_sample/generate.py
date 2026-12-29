"""Run with ComfyUI's Python and pass a clean ComfyUI checkout and an isolated base directory."""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
sys.path.insert(0, str(Path(__file__).parents[2]))
base = Path(sys.argv[2]).resolve()
sys.argv = [sys.argv[0], "--cpu", "--base-directory", str(base)]


def main():
    from comfy import options

    options.enable_args_parsing()
    import folder_paths
    import nodes
    import torch
    from comfy.model_patcher import ModelPatcher
    from comfy.sd import CLIP
    from loader import LoraReaderLoader, bind
    from safetensors.torch import save_file

    folder = base / "models" / "loras" / "LR-synthetic"
    folder.mkdir(exist_ok=True, parents=True)
    rows = []
    for i, title in enumerate(["Watercolor", "Film Light", "Detail"], 1):
        file = folder / (title + ".safetensors")
        tensors = {}
        for prefix in ("diffusion_model.proj", "text_encoders.proj"):
            tensors[prefix + ".lora_up.weight"] = torch.ones(2, 1) * i
            tensors[prefix + ".lora_down.weight"] = torch.ones(1, 2)
        if not file.exists():
            save_file(tensors, file)
        name = str(file.relative_to(folder.parent))
        sha = bind(name, set(folder_paths.get_filename_list("loras")))
        rows.append(
            {
                "name": name,
                "row_id": str(i),
                "sha256": sha,
                "enabled": True,
                "strength_model": 0.8,
                "strength_clip": 0.6,
                "trigger_words": title,
            }
        )
    cpu = torch.device("cpu")

    def layer():
        obj = torch.nn.Module()
        obj.proj = torch.nn.Linear(2, 2, bias=False)
        return obj

    unet = torch.nn.Module()
    unet.diffusion_model = layer()
    unet.model_config = SimpleNamespace(unet_config={})
    model = ModelPatcher(unet, cpu, cpu)
    clip = CLIP(no_init=True)
    clip.cond_stage_model = layer()
    clip.patcher = ModelPatcher(clip.cond_stage_model, cpu, cpu)
    clip.tokenizer = clip.layer_idx = None
    clip.tokenizer_metadata = {}
    clip.tokenizer_options = {}
    clip.use_clip_schedule = clip.apply_hooks_to_conds = False

    def load(items, m=model, c=clip):
        return LoraReaderLoader().load(
            json.dumps(
                {
                    "schema_version": 1,
                    "engine": "native",
                    "snapshot_id": "sample",
                    "rows": items,
                }
            ),
            m,
            c,
        )

    def patches(pair):
        return [
            [p[0] for p in obj.patches[key]]
            for obj, key in [
                (pair[0], "diffusion_model.proj.weight"),
                (pair[1].patcher, "proj.weight"),
            ]
        ]

    native = nodes.LoraLoader().load_lora(model, clip, rows[0]["name"], 0.8, 0.6)
    first = load(rows[:1])
    assert patches(native) == patches(first) == [[0.8], [0.6]]
    for expected, actual, key in [
        (native[0], first[0], "diffusion_model.proj.weight"),
        (native[1].patcher, first[1].patcher, "proj.weight"),
    ]:
        expected_tensor = expected.patch_weight_to_device(key, cpu, return_weight=True)
        actual_tensor = actual.patch_weight_to_device(key, cpu, return_weight=True)
        assert torch.equal(actual_tensor, expected_tensor)
        assert not torch.equal(actual_tensor, expected.model.state_dict()[key])

    assert patches(load(rows)) == [[0.8] * 3, [0.6] * 3]
    assert load(rows, c=None)[1] is None and load(rows, m=None)[0] is None
    assert load([dict(r, enabled=False) for r in rows])[:2] == (model, clip)
    assert not model.patches and not clip.patcher.patches
    print("Native parity, 3 patches per branch, single branches and bypass OK")
    print(json.dumps(rows))


if __name__ == "__main__":
    main()
