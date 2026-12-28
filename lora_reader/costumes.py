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
        cover = entry.get("main_preview_index", 0)
        if type(cover) is not int:
            cover = 0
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
                entry["main_preview_index"] = max(
                    0, min(cover - removed_before, len(kept) - 1)
                )
    if not changed:
        return {}
    target = destination / side.name if destination else side
    return {target.relative_to(root).as_posix(): record}
