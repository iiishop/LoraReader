"""Costume sidecars refer only to previews owned by the current model."""

from urllib.parse import parse_qs

from werkzeug.exceptions import Conflict, Forbidden, UnprocessableEntity

from .files import images, inside, leaf, load, safe_names


def _candidates(ref):
    """Legacy gallery URLs used literal +, form URLs used + for spaces."""
    if not isinstance(ref, str):
        return set()
    try:
        if not ref.startswith("/preview?"):
            return {leaf(ref)}
        query = ref.partition("?")[2]
        names = set()
        for encoded in {query, query.replace("+", "%2B")}:
            files = parse_qs(
                encoded, keep_blank_values=True, errors="strict", max_num_fields=8
            ).get("file", [])
            if len(files) != 1:
                return set()
            names.add(leaf(files[0]))
        return names
    except (Forbidden, ValueError):
        return set()


def _filename(ref, owned):
    matches = _candidates(ref) & owned
    return matches.pop() if len(matches) == 1 else None


def reserved_previews(model):
    """A missing sidecar reference must not acquire an unrelated upload."""
    record = load(inside(model.parent, model.stem + ".json"), {})
    rows = record.get("costumes")
    if not isinstance(rows, list):
        return set()
    return {
        name
        for row in rows
        if isinstance(row, dict) and isinstance(row.get("previews"), list)
        for ref in row["previews"]
        for name in _candidates(ref)
    }


def check_swap(model, a, b, main, other):
    """A suffix change can create two new slots, even with no files there."""
    if main == b:
        raise Conflict("Ambiguous preview names")
    if any(path not in (a, b) and path.exists() for path in (main, other)):
        raise Conflict("Destination exists")
    sources = {a.name, b.name}
    created = {main.name, other.name} - sources
    if created:
        uninvolved = reserved_previews(model) - sources
        if {n.casefold() for n in created} & {n.casefold() for n in uninvolved}:
            raise Conflict("Costume preview name conflict")


def validate(model, entries):
    """Validate the full ordered array. Names are labels, never merge keys."""
    if not isinstance(entries, list):
        raise UnprocessableEntity("Expected a costume array")
    owned = set(images(safe_names(model.parent)).get(model.stem, []))
    for entry in entries:
        if not isinstance(entry, dict) or not all(
            isinstance(entry.get(key), str) for key in ("name", "prompt")
        ):
            raise UnprocessableEntity("Expected costume name and prompt")
        refs = entry.get("previews", [])
        cover = entry.get("main_preview_index", 0)
        if (
            not isinstance(refs, list)
            or type(cover) is not int
            or not 0 <= cover < max(1, len(refs))
        ):
            raise UnprocessableEntity("Invalid costume previews or cover")
        names = [_filename(ref, owned) for ref in refs]
        if None in names:
            raise UnprocessableEntity("Preview does not belong to this model")
        entry["previews"] = names
        entry["main_preview_index"] = cover
    return entries


def updates(root, model, pictures, mapping, destination=None):
    """Return journal updates. A None target removes every occurrence."""
    side = inside(model.parent, model.stem + ".json")
    record = load(side, {})
    entries = record.get("costumes")
    if not isinstance(entries, list):
        return {}
    owned = set(pictures)
    changed = False
    for entry in entries:
        if not isinstance(entry, dict) or not isinstance(entry.get("previews"), list):
            continue
        refs = entry["previews"]
        cover = _cover(entry)
        kept = []
        removed_before = 0
        for i, ref in enumerate(refs):
            name = _filename(ref, owned)
            if name not in mapping:
                kept.append(ref)
            elif mapping[name] is None:
                removed_before += i < cover
            else:
                kept.append(mapping[name])
        if kept != refs:
            changed = True
            entry["previews"] = kept
            if len(kept) < len(refs):
                entry["main_preview_index"] = _clamp(cover - removed_before, kept)
    if not changed:
        return {}
    target = destination / side.name if destination else side
    return {target.relative_to(root).as_posix(): record}


def same_snapshot(current, expected):
    """JSON numbers compare by value, but booleans are distinct from 0 and 1."""
    if isinstance(current, dict):
        return (
            isinstance(expected, dict)
            and current.keys() == expected.keys()
            and all(
                same_snapshot(value, expected[key]) for key, value in current.items()
            )
        )
    if isinstance(current, list):
        return (
            isinstance(expected, list)
            and len(current) == len(expected)
            and all(same_snapshot(a, b) for a, b in zip(current, expected, strict=True))
        )
    if isinstance(current, bool) or isinstance(expected, bool):
        return current is expected
    return current == expected


def _index(value, size):
    if type(value) is not int or not 0 <= value < size:
        raise UnprocessableEntity("Invalid costume index or slot")
    return value


def _row(rows, index):
    row = rows[_index(index, len(rows))]
    if not isinstance(row, dict) or not isinstance(row.get("previews", []), list):
        raise UnprocessableEntity("Invalid costume previews")
    return row


def _cover(row):
    cover = row.get("main_preview_index")
    return cover if type(cover) is int else 0


def _clamp(cover, refs):
    return max(0, min(cover, len(refs) - 1))


def _matches(row, name, owned):
    return [
        i
        for i, ref in enumerate(row.get("previews", []))
        if _filename(ref, owned) == name
    ]


def edit_preview(rows, owned, change, undo):
    """Apply one checked edit in memory. Return (changed, inverse)."""
    name = change["filename"]
    target = _row(rows, change["target_index"])
    origin = change["source_index"]
    source = _row(rows, origin) if origin is not None else None
    matches = _matches(target, name, owned)
    if undo:
        _restore(change, target, source, matches, owned)
        return True, None

    slots = _matches(source, name, owned) if source is not None else []
    if source is not None and not slots:
        raise Conflict("Costume preview changed")
    if source is target or (source is None and matches):
        return False, None

    refs = target.get("previews", [])
    inverse = {
        "filename": name,
        "image_id": change["image_id"],
        "target_index": change["target_index"],
        "added_to_target": not matches,
        "restore_target_cover": _clamp(_cover(target), refs),
        "source_index": origin,
        "restore_source_slots": slots,
        "restore_source_cover": None,
    }
    if source is not None:
        cover = _cover(source)
        inverse["restore_source_cover"] = _clamp(cover, source["previews"])
        removed = set(slots)
        kept = [ref for i, ref in enumerate(source["previews"]) if i not in removed]
        source["previews"] = kept
        source["main_preview_index"] = _clamp(
            cover - sum(i < cover for i in slots), kept
        )
    if not matches:
        cover = target.get("main_preview_index")
        if (
            type(cover) is not int
            or not 0 <= cover < len(refs)
            or _filename(refs[cover], owned) is None
        ):
            target["main_preview_index"] = len(refs)
        target["previews"] = [*refs, name]
    return True, inverse


def _restore(change, target, source, matches, owned):
    added = change["added_to_target"]
    slots = change["restore_source_slots"]
    cover = change["restore_source_cover"]
    if (
        type(added) is not bool
        or not isinstance(slots, list)
        or source is target
        or (source is None and (slots or cover is not None or not added))
        or (source is not None and not slots)
    ):
        raise UnprocessableEntity("Invalid costume undo")
    if not matches:
        raise Conflict("Costume preview changed")
    refs = target["previews"]
    target_cover = _index(change["restore_target_cover"], max(1, len(refs) - added))
    if added:
        refs.pop(matches[-1])
        target["main_preview_index"] = target_cover
    if source is not None:
        name = change["filename"]
        if _matches(source, name, owned):
            raise Conflict("Costume preview changed")
        refs = source.setdefault("previews", [])
        previous = -1
        for slot in slots:
            if _index(slot, len(refs) + 1) <= previous:
                raise UnprocessableEntity("Expected ascending costume slots")
            refs.insert(slot, name)
            previous = slot
        source["main_preview_index"] = _index(cover, len(refs))
