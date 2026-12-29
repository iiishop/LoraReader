export function segments(value) {
  const parts = [];
  let start = 0,
    depth = 0,
    escaped = false;
  for (let i = 0; i < value.length; i++) {
    const ch = value[i];
    if (!escaped) {
      if ("([{".includes(ch)) depth++;
      if (depth && ")]}".includes(ch)) depth--;
      if (!depth && ",，\n".includes(ch)) {
        parts.push({ raw: value.slice(start, i), sep: ch });
        start = i + 1;
      }
    }
    escaped = !escaped && ch === "\\";
  }
  parts.push({ raw: value.slice(start), sep: "" });
  return parts;
}
// Record the exact mirror boundary before the first append. Zero denotes
// an independent scene, even if later appends happen to match its text.
export function mirrorsOriginal(d) {
  const length = d.atelier_scene_mirror_length ?? d.original_positive?.length;
  return (
    !!d.scene &&
    length === d.scene.length &&
    d.original_positive?.slice(0, length) === d.scene
  );
}

export function appendLegacy(d, terms) {
  d.atelier_scene_mirror_length = mirrorsOriginal(d) ? d.scene.length : 0;
  d.original_positive = join(d.original_positive, terms.join(", "));
}

export function splitScene(d, selected) {
  const original = d.original_positive ?? "";
  const scene = mirrorsOriginal(d) ? "" : d.scene;
  const kept = segments(original).filter((_, i) => !selected.has(i));
  const remaining = kept
    .map((x, i) => x.raw + (i < kept.length - 1 ? x.sep : ""))
    .join("");
  if (!scene) return remaining;
  return remaining ? remaining + ", " + scene : scene;
}

export function words(v) {
  return (
    Array.isArray(v)
      ? v
      : typeof v === "string"
        ? segments(v).map((x) => x.raw)
        : []
  )
    .filter((x) => typeof x === "string")
    .map((x) => x.trim())
    .filter(Boolean);
}
export const join = (...v) => v.filter((x) => x?.trim()).join(", ");
export const outfit = (r) =>
  r?.copied_costume ||
  r?.costume ||
  (r?.costume_words ? { name: "旧衣装", prompt: r.costume_words } : null);
export function layers(d) {
  const terms = new Map();
  for (const r of d.rows) {
    const mode = r.trigger_mode ?? "both";
    if (
      !r.enabled ||
      mode === "manual" ||
      !(r.strength_model || r.strength_clip || r.strength_schedule)
    )
      continue;
    for (const [layer, value] of [
      ["core_only", r.trigger_words],
      ["costume_only", outfit(r)?.prompt ?? r.costume_words],
      ["extra", r.extra_triggers],
    ]) {
      if (layer !== "extra" && mode !== "both" && mode !== layer) continue;
      for (const term of new Set(words(value))) {
        if (!terms.has(term)) terms.set(term, []);
        terms.get(term).push({ row_id: r.row_id, layer, term });
      }
    }
  }
  return terms;
}
export function resolve(d, scene = "", negative = "") {
  const terms = d.preserve_original_prompt ? new Map() : layers(d);
  return {
    terms,
    positive: d.preserve_original_prompt
      ? join(d.original_positive, scene)
      : join([...terms.keys()].join(", "), d.scene, scene),
    negative: join(d.negative, negative),
  };
}
// Project exclusions into native fields, so legacy Loaders execute the preview.
// Retain only the muted term and its original position for undo across reloads.
export function toggle(d, source) {
  const r = d.rows.find((r) => r.row_id === source.row_id);
  if (!r || r.locked) return;
  const { layer, term } = source;
  const owner = layer === "costume_only" ? r.copied_costume || r.costume : null;
  const key = owner
    ? "prompt"
    : {
        core_only: "trigger_words",
        costume_only: "costume_words",
        extra: "extra_triggers",
      }[layer];
  const target = owner || r;
  const list = words(target[key]);
  const excluded = (d.excluded_terms ??= []);
  const muted = excluded.filter(
    (x) => x?.row_id === r.row_id && x.name === r.name && x.layer === layer,
  );
  // Positions refer to the whole layer, including other currently muted words.
  const positions = muted.map((x) => x.position).sort((a, b) => a - b);
  if (excluded.includes(source)) {
    if (!list.includes(term))
      list.splice(
        source.position - positions.filter((x) => x < source.position).length,
        0,
        term,
      );
    excluded.splice(excluded.indexOf(source), 1);
  } else {
    let position = list.indexOf(term);
    if (position < 0) return;
    for (const index of positions) if (index <= position) position++;
    excluded.push({ ...source, name: r.name, position });
    target[key] = list.filter((x) => x !== term);
    return;
  }
  target[key] = list;
}
export function clearMuted(d, r, layer) {
  if (Array.isArray(d.excluded_terms))
    d.excluded_terms = d.excluded_terms.filter(
      (s) => s?.row_id !== r.row_id || (layer && s.layer !== layer),
    );
}
export function costumes(rows) {
  if (!Array.isArray(rows)) return [];
  return rows.flatMap((x, index) => {
    if (
      typeof x?.name !== "string" ||
      !x.name.trim() ||
      /^default$/i.test(x.name.trim()) ||
      !words(x.prompt).length
    )
      return [];
    const previews = Array.isArray(x.previews) ? x.previews : [];
    const ref = previews[x.main_preview_index ?? 0];
    return [
      {
        name: x.name,
        prompt: x.prompt,
        index,
        ref: typeof ref === "string" ? ref : null,
        marked: markedTerms(x),
      },
    ];
  });
}
export function cover(ref, names) {
  if (!ref) return -1;
  const files = new Set();
  if (ref.startsWith("/preview?")) {
    if (ref.slice(9).split("&").length > 8) return -1;
    for (const q of [ref.slice(9), ref.slice(9).replaceAll("+", "%2B")]) {
      const all = new URLSearchParams(q).getAll("file");
      if (all.length !== 1) return -1;
      files.add(all[0]);
    }
  } else files.add(ref);
  const found = names.flatMap((name, i) => (files.has(name) ? [i] : []));
  return found.length === 1 ? found[0] : -1;
}
export function notes(text) {
  const result = [];
  let title = "",
    body = [];
  const flush = () => {
    if (body.length)
      result.push({
        name: title || "候选 " + (result.length + 1),
        prompt: body.join("\n"),
      });
    title = "";
    body = [];
  };
  for (const block of String(text ?? "")
    .trim()
    .split(/\r?\n\s*\r?\n/)) {
    const lines = block
      .split(/\r?\n/)
      .map((x) => x.trim())
      .filter(Boolean);
    if (
      lines.length > 1 &&
      lines[0].length <= 20 &&
      !/[,，(：:]/.test(lines[0]) &&
      !lines.some((x) => /^[^:：()[\]{}<>]{1,50}[:：]/.test(x))
    ) {
      result.push({
        name: lines[0].replace(/^#+\s*/, ""),
        prompt: lines.slice(1).join(", "),
      });
      continue;
    }
    for (const line of lines) {
      const match = line.match(/^([^:：()[\]{}<>]{1,60})[:：]\s*(.*)$/);
      if (!line) {
        flush();
        continue;
      }
      if (match || /^(?:#{1,6}\s|【|\[)/.test(line)) {
        flush();
        title = match?.[1] || line.replace(/^#+\s*/, "");
        if (match?.[2]) {
          body.push(match[2]);
          flush();
        }
      } else {
        body.push(line);
        if (!title) flush();
      }
    }
    flush();
  }
  return result;
}
export function markedTerms(card) {
  const marked = card.marked;
  return [
    ...new Set([
      ...(marked && typeof marked === "object" && !Array.isArray(marked)
        ? Object.values(marked).flatMap(words)
        : words(marked)),
      ...words(card.identity_words),
      ...words(card.hair_words),
      ...words(card.eye_words),
    ]),
  ];
}
export function choices(card, core) {
  const blocked = new Set([...words(core), ...markedTerms(card)]);
  return [...new Set(words(card.prompt))].map((term) => ({
    term,
    selected: !blocked.has(term) && !/_outfit/i.test(term),
  }));
}
export function wear(d, r, card, mode, from = null, selected = null) {
  if (!r || r.locked) return;
  clearMuted(d, r, "costume_only");
  delete r.costume_words;
  const item = card?.prompt
    ? {
        name: card.name,
        prompt: selected ?? card.prompt,
        source: from ?? r.name,
        original_prompt: selected ?? card.original_prompt ?? card.prompt,
        preview: card.ref ?? card.preview ?? null,
        index: card.index,
      }
    : null;
  if (item) {
    const marked = markedTerms(card).filter(
      (term) => !selected || selected.includes(term),
    );
    if (marked.length) item.marked = marked;
  }
  r.costume = from
    ? { name: item.name, prompt: [] }
    : item || { name: "本体", prompt: [] };
  r.copied_costume = from ? item : null;
  r.trigger_mode = mode;
}
export function gesture(x, y) {
  return Math.abs(x) > 52 && Math.abs(x) > Math.abs(y)
    ? x < 0
      ? "both"
      : "costume_only"
    : null;
}
export function wheelSteps() {
  let amount = 0,
    last = -Infinity;
  return (delta, time) => {
    if (time - last >= 160 || amount * delta < 0) amount = 0;
    last = time;
    amount += delta;
    const steps = Math.trunc(amount / 32);
    amount -= steps * 32;
    return steps || 0;
  };
}
