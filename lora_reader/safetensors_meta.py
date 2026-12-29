"""Read only the length-prefixed JSON. Never materialize tensor data."""

import hashlib
import json
import re

MAX_HEADER = 64 * 1024 * 1024
MODELS = {
    "KREA2": r"krea[ _.-]*2",
    "NoobAI": r"noob[ _-]*ai|nai[-_]xl",
    "Illustrious": r"illustrious",
    "Pony": r"pony",
    "MOSS": r"moss",
    "Qwen": r"qwen",
    "Anima": r"\banima(?:\b|[_0-9])",
    "Wan": r"\bwan(?:\b|[_2])",
    "Chroma": r"chroma",
    "Flux": r"flux",
    "SD3": r"(?:sd|stable[-_ ]diffusion)[-_ ]?3",
    "SDXL": r"sd[-_ ]?xl|stable[-_ ]diffusion[-_ ]xl",
    "SD1.5": r"sd[-_ ]?1[._-]?5|v1[._-]5|sd_v1",
}
STRUCTURE = {
    "Chroma": ("distilled_guidance_layer",),
    "Qwen": ("qwen", "img_mod_1", "txt_mod_1"),
    "Wan": ("cross_attn_k_img", "blocks_0_self_attn_q"),
    "SD3": ("joint_blocks", "context_block_adaln_modulation"),
    "Flux": ("double_blocks", "single_blocks", "single_transformer_blocks"),
    "SD1.5": ("down_blocks_3", "lora_te_text_model_encoder_layers_"),
    "SDXL": ("conditioner_embedders_1", "down_blocks_2", "lora_te2_"),
}


def identify(meta, keys):
    generic = None
    for field in (
        "modelspec.architecture",
        "ss_sd_model_name",
        "ss_base_model_version",
        "ss_training_comment",
        "modelspec.title",
        "notes",
    ):
        value = str(meta.get(field, "")).lower()
        if not value:
            continue
        for label, pattern in MODELS.items():
            if re.search(pattern, value):
                candidate = {
                    "base_model": label,
                    "confidence": 0.65
                    if field in ("notes", "ss_training_comment")
                    else 0.95,
                    "model_info": [field + ": " + value[:128]],
                }
                if label not in ("SDXL", "Flux"):
                    return candidate
                generic = generic or candidate
                break
    if generic:
        return generic
    names = "\n".join(keys).lower().replace(".", "_")
    for label, parts in STRUCTURE.items():
        for part in parts:
            if part in names:
                return {
                    "base_model": label,
                    "confidence": 0.75,
                    "model_info": ["tensor: " + part],
                }
    return {"base_model": "Unknown", "confidence": 0, "model_info": []}


def read_header(path):
    with path.open("rb") as stream:
        prefix = stream.read(8)
        size = int.from_bytes(prefix, "little")
        if (
            len(prefix) != 8
            or not 2 <= size <= MAX_HEADER
            or size > path.stat().st_size - 8
        ):
            raise ValueError("invalid header length")
        raw = stream.read(size)
    if len(raw) != size:
        raise ValueError("truncated header")
    data = json.loads(raw.decode("utf8"))
    if not isinstance(data, dict):
        raise json.JSONDecodeError("Expected an object", "", 0)
    meta = data.pop("__metadata__", {})
    if not isinstance(meta, dict) or not all(isinstance(v, str) for v in meta.values()):
        raise ValueError("invalid metadata")
    return meta, tuple(data), hashlib.sha256(raw).hexdigest()
