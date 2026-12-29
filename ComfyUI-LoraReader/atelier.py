"""Read-only costume metadata and dependency-free snapshot projection."""

import asyncio
import hashlib
import json
import os
import stat


def words(value):
    if isinstance(value, list):
        return [x.strip() for x in value if isinstance(x, str) and x.strip()]
    if not isinstance(value, str):
        return []
    result = []
    depth = start = 0
    escaped = False
    for i, char in enumerate(value):
        if not escaped:
            if char in "([{":
                depth += 1
            elif depth and char in ")]}":
                depth -= 1
            elif not depth and char in ",，\n":
                result.append(value[start:i].strip())
                start = i + 1
        escaped = not escaped and char == "\\"
    return [x for x in [*result, value[start:].strip()] if x]


def sources(snapshot):
    """Use the same effective layer fields consumed by the native Loader."""
    result = {}
    if snapshot.get("preserve_original_prompt"):
        return result
    for row in snapshot["rows"]:
        mode = row.get("trigger_mode", "both")
        if (
            mode == "manual"
            or not row["enabled"]
            or not (
                row["strength_model"]
                or row["strength_clip"]
                or row.get("strength_schedule")
            )
        ):
            continue
        outfit = row.get("copied_costume") or row.get("costume") or {}
        for layer, value in (
            ("core_only", row.get("trigger_words")),
            ("costume_only", outfit.get("prompt", row.get("costume_words"))),
            ("extra", row.get("extra_triggers")),
        ):
            if layer == "extra" or mode in ("both", layer):
                for term in words(value):
                    result.setdefault(term, []).append((row["row_id"], layer))
    return result


def costume_cards(rows):
    """Keep the original slot and resolve its cover before dropping bad refs."""
    if not isinstance(rows, list):
        return []
    cards = []
    for i, row in enumerate(rows):
        if not isinstance(row, dict) or not isinstance(row.get("name"), str):
            continue
        name = row["name"].strip()
        if not name or name.lower() == "default" or not words(row.get("prompt")):
            continue
        refs = row.get("previews")
        pos = row.get("main_preview_index", 0)
        ref = (
            refs[pos]
            if isinstance(refs, list) and type(pos) is int and 0 <= pos < len(refs)
            else None
        )
        marked = row.get("marked")
        groups = marked.values() if isinstance(marked, dict) else [marked]
        excluded = [term for group in groups for term in words(group)]
        for field in ("identity_words", "hair_words", "eye_words"):
            excluded.extend(words(row.get(field)))
        cards.append(
            {
                "index": i,
                "name": row["name"],
                "prompt": row["prompt"],
                "ref": ref if isinstance(ref, str) else None,
                "marked": list(dict.fromkeys(excluded)),
            }
        )
    return cards


def copy_terms(costume, core, marked=()):
    excluded = set(words(core) + words(marked))
    return [
        (term, term not in excluded and "_outfit" not in term.lower())
        for term in dict.fromkeys(words(costume.get("prompt")))
    ]


def _read(path):
    limit = 1024 * 1024
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            return {}
        with path.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                return {}
            data = stream.read(limit + 1)
        if len(data) <= limit:
            value = json.loads(data)
            if isinstance(value, dict):
                json.dumps(value, allow_nan=False)
                return value
    except (ValueError, RecursionError, OSError):
        pass
    return {}


def _metadata(key, entry, gallery):
    name, model, images = entry
    roots = gallery._roots()
    if (
        gallery._locations(name, roots) != [model]
        or hashlib.sha256(
            repr((roots, name, gallery._stamp(model))).encode()
        ).hexdigest()
        != key
    ):
        return None
    side = _read(model.with_suffix(".json"))
    custom = _read(model.with_suffix(".custom.info.json"))
    civit = _read(model.with_suffix(".civitai.info"))
    result = {
        k: side[k]
        for k in (
            "activation_text",
            "preferred_weight",
            "notes",
            "costumes",
            "trained_words",
            "trigger_words",
            "custom_prompt",
        )
        if k in side
    }
    for field in ("activation_text", "preferred_weight"):
        if field.replace("_", " ") in side:
            result[field] = side[field.replace("_", " ")]
    for field, data, alias in (
        ("trained_words", civit, "trainedWords"),
        ("trigger_words", civit, "triggerWords"),
        ("custom_prompt", custom, "custom_prompt"),
    ):
        if field in data or alias in data:
            result[field] = data.get(field, data.get(alias))
    if "costumes" in result:
        rows = result.pop("costumes")
        result["cards"] = costume_cards(rows)
        if isinstance(rows, list):
            for item in rows:
                if (
                    isinstance(item, dict)
                    and str(item.get("name")).strip().lower() == "default"
                ):
                    result["default_words"] = item.get("prompt")
                    break
    result["pictures"] = [p.name for p in images]
    return result


async def metadata(request):
    from aiohttp import web

    from . import gallery

    gallery._guard(request, web, local=True)
    key = request.query.get("key", "")
    entry = gallery._catalog.get(key)
    try:
        if entry:
            async with gallery._slots:
                result = await asyncio.to_thread(_metadata, key, entry, gallery)
                if result is not None:
                    return web.json_response(result, headers=gallery._headers)
    except (OSError, RuntimeError, ValueError):
        pass
    raise web.HTTPNotFound()


def register_routes(routes):
    # Metadata is optional when the host only exposes submission routes.
    get = getattr(routes, "get", None)
    if callable(get):
        get("/lorareader/v1/atelier/metadata")(metadata)
