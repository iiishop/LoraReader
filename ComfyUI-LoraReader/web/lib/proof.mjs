const costumeKeys = ["costume", "costume_words", "copied_costume"];
export const layerLabels = {
  character: "角色",
  costume: "衣装",
  style: "画风",
  other: "其他模型",
  scene: "场景",
  negative: "负向",
  sampling: "生成设置",
};
const group = (r) =>
  ["character", "style"].includes(r.role) ? r.role : "other";
const hasCostume = (r) => costumeKeys.some((k) => r[k]);
export function layerValue(record, key) {
  const s = record.snapshot;
  if (key === "sampling")
    return Object.keys(record.sampling ?? {}).length ? record.sampling : null;
  if (key === "scene" || key === "negative") return s[key];
  if (key === "costume")
    return s.rows
      .filter(hasCostume)
      .map((r) => ({ name: r.name, ...outfit(r) }));
  return s.rows.filter((r) => group(r) === key);
}
function outfit(row) {
  return Object.fromEntries(
    costumeKeys.filter((k) => row[k] != null).map((k) => [k, row[k]]),
  );
}
function locked(doc, key) {
  return (
    doc.locks?.[key] ||
    doc[key + "_locked"] ||
    doc.locked_layers?.includes?.(key)
  );
}

// Work on the opening snapshot. Loader.apply owns identity checks and Undo.
export function borrow(current, source, key) {
  const draft = structuredClone(current);
  const all = key === "all";
  const skipped = [];
  if (source.engine !== draft.engine) throw Error("加载方式不同，请先核对引擎");
  for (const field of ["scene", "negative"]) {
    if ((all || key === field) && typeof source[field] === "string") {
      if (locked(draft, field)) skipped.push(layerLabels[field]);
      else draft[field] = source[field];
    }
  }
  if (all) {
    for (const k of ["preserve_original_prompt", "original_positive"]) {
      if (k in source && !locked(draft, "scene")) draft[k] = source[k];
    }
  }
  if (key === "costume") {
    for (const row of source.rows.filter(hasCostume)) {
      const target = draft.rows.find(
        (r) => row.sha256 && row.sha256 === r.sha256,
      );
      if (
        !target ||
        target.locked ||
        target.costume_locked ||
        locked(draft, key)
      ) {
        skipped.push(row.name + "（锁定或未找到同一文件）");
        continue;
      }
      for (const k of costumeKeys) delete target[k];
      Object.assign(target, outfit(row));
    }
  } else if (!["scene", "negative"].includes(key)) {
    const selected = (r) => all || group(r) === key;
    const fixed = (r) =>
      r.locked ||
      locked(draft, group(r)) ||
      (hasCostume(r) && (r.costume_locked || locked(draft, "costume")));
    const lockedRows = draft.rows.filter(fixed);
    const incoming = source.rows
      .filter(selected)
      .filter(
        (r) =>
          !locked(draft, group(r)) &&
          !lockedRows.some(
            (old) =>
              old.name === r.name || (old.sha256 && old.sha256 === r.sha256),
          ),
      );
    if (!incoming.length && source.rows.some(selected))
      return { draft, skipped: [...skipped, "目标层或模型已锁定"] };
    const next = [];
    for (const old of draft.rows) {
      if (!selected(old) || fixed(old)) {
        if (selected(old)) skipped.push(old.name);
        next.push(old);
        continue;
      }
      const row = incoming.shift();
      if (row) next.push(copy(row, old));
      else if (draft.rows.slice(next.length + 1).some(fixed)) {
        next.push(old);
        skipped.push(old.name + "（保留锁定行位置）");
      }
    }
    for (const row of incoming) next.push(copy(row));
    draft.rows = next;
    function copy(row, old) {
      const out = structuredClone(row);
      out.row_id = old?.row_id ?? crypto.randomUUID();
      out.locked = false;
      if (!all || locked(draft, "costume") || old?.costume_locked) {
        for (const k of costumeKeys) delete out[k];
        if (old && old.sha256 && old.sha256 === row.sha256)
          Object.assign(out, outfit(old));
      }
      return out;
    }
  }
  return { draft, skipped };
}
