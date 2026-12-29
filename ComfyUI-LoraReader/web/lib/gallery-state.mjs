export function describe(item, marks = {}) {
  const parts = item.name.split(/[\\/]/);
  const title = parts.pop().replace(/\.[^.]+$/, "");
  const folder = parts.join("/");
  const model = {
    ...item,
    ...marks,
    name: item.name,
    key: item.key,
    images: item.images,
    title,
    folder,
  };
  model.search = [
    item.name,
    folder,
    model.notes,
    model.words,
    model.costumes,
    model.category,
    model.base,
  ]
    .join(" ")
    .toLowerCase();
  return model;
}

export function matches(item, { folder, recursive, query, filters }) {
  if (
    folder !== null &&
    item.folder !== folder &&
    !(recursive && (!folder || item.folder.startsWith(folder + "/")))
  )
    return false;
  return (
    query
      .toLowerCase()
      .trim()
      .split(/\s+/)
      .every((part) => item.search.includes(part)) &&
    Object.entries(filters).every(
      ([key, value]) => !value || (item[key] || "未知") === value,
    )
  );
}

// A replacement carries only row-level state. Old hashes, automatic words and
// model-specific bindings must never migrate to a different registered file.
export function hasManualWords(row) {
  if (row?.trigger_mode === "manual") return true;
  return (
    row?.trigger_source === "manual" &&
    [row.trigger_words]
      .flat()
      .some((word) => typeof word === "string" && word.trim().length > 0)
  );
}

export function makeRow(model, previous, keep) {
  const manual = hasManualWords(previous);
  const row = {
    ...previous,
    row_id: previous?.row_id ?? crypto.randomUUID(),
    name: model.name,
    enabled: previous?.enabled ?? true,
    locked: false,
    strength_model: model.m ?? 1,
    strength_clip: model.c ?? 1,
    linked: (model.m ?? 1) === (model.c ?? 1),
    trigger_words: manual
      ? previous.trigger_words
      : (model.words || "")
          .split(/[,，]/)
          .map((s) => s.trim())
          .filter(Boolean),
    trigger_source: manual ? "manual" : "gallery",
    trigger_mode: previous?.trigger_mode ?? "both",
    role: previous?.role ?? "other",
  };
  if (previous && keep)
    for (const field of ["strength_model", "strength_clip", "linked"])
      row[field] = previous[field];
  for (const field of [
    "sha256",
    "reader_rel_path",
    "costume",
    "costume_words",
    "costumes",
    "copied_costume",
    "extra_triggers",
    "preferred_weight_hint",
  ])
    delete row[field];
  return row;
}

// Show even dormant bindings: a copied costume can mask legacy words.
export function removedBindings(row) {
  const fields = [
    ["衣装", row.costume?.prompt || row.costume?.name],
    ["衣装词", row.costume_words],
    ["已复制衣装", row.copied_costume?.prompt || row.copied_costume?.name],
    [
      "衣装列表",
      Array.isArray(row.costumes) &&
        row.costumes.map((c) => c?.name || c?.prompt || c),
    ],
    ["补充词", row.extra_triggers],
  ];
  return fields
    .filter(([, value]) => value && String(value).trim())
    .map(([label, value]) => label + "　− " + String(value));
}

export function reorder(rows, from, to) {
  const result = rows.slice();
  if (!rows[from] || !rows[to] || rows[from].locked || rows[to].locked)
    return result;
  const movable = rows.filter((r) => !r.locked);
  movable.splice(
    movable.indexOf(rows[to]),
    0,
    ...movable.splice(movable.indexOf(rows[from]), 1),
  );
  let i = 0;
  return result.map((r) => (r.locked ? r : movable[i++]));
}

export function removeSelected(rows, ids) {
  const boundary = rows.findLastIndex((r) => r.locked);
  return rows.filter((r, i) => i <= boundary || !ids.has(r.row_id));
}

// One session per dialog. Navigation and metadata edits never share preferences
// between candidates, even when two directories contain the same basename.
export function replacementSession(original) {
  const target = Object.freeze(structuredClone(original));
  const preferences = new Map();
  function derive(item, rows, toggle) {
    const position = rows.findIndex((row) => row.row_id === target.row_id);
    const current = rows[position];
    const existing = rows.find((row) => row.name === item.name);
    const enabled =
      !!current &&
      !current.locked &&
      !target.locked &&
      !item.missing &&
      item.name !== target.name &&
      (!existing || existing === current);
    if (enabled && toggle !== undefined) preferences.set(item.name, toggle);
    const keep = enabled && preferences.get(item.name) === true;
    const candidate = enabled
      ? makeRow(item, target, keep)
      : structuredClone(existing ?? target);
    return {
      position,
      enabled,
      keep,
      candidate,
      selected: enabled && existing === current,
    };
  }
  return { target, derive };
}
