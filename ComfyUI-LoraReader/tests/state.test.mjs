import test from "node:test";
import assert from "node:assert/strict";
import {
  describe,
  matches,
  makeRow,
  removeSelected,
  reorder,
} from "../web/lib/gallery-state.mjs";

test("Windows navigation never rewrites execution names", () => {
  const item = describe(
    { name: "IL\\子目录\\A +#%.safetensors" },
    { notes: "雨夜", words: "watercolor", costumes: "蓝裙", dim: "32" },
  );
  const state = {
    folder: "IL",
    recursive: true,
    query: "A 子目录 雨夜 WATER 蓝裙",
    filters: { dim: "32", base: "未知" },
  };
  assert.ok(matches(item, state));
  assert.equal(makeRow(item).name, "IL\\子目录\\A +#%.safetensors");
  assert.ok(!matches(item, { ...state, recursive: false }));
  assert.ok(!matches(item, { ...state, folder: "I" }));
});

test("sort around locked slots and reject destructive compaction", () => {
  const rows = [0, 1, 2, 3].map((row_id) => ({ row_id, locked: row_id === 1 }));
  assert.deepEqual(
    reorder(rows, 3, 0).map((r) => r.row_id),
    [3, 1, 0, 2],
  );
  assert.deepEqual(reorder(rows, 1, 2), rows);
  assert.deepEqual(
    removeSelected(rows, new Set([0, 1, 2, 3])),
    rows.slice(0, 2),
  );
});

test("replacement does not leak file-specific data", () => {
  const old = {
    row_id: "stable",
    enabled: false,
    strength_model: 0.2,
    strength_clip: 0.8,
    linked: false,
    sha256: "old",
    trigger_words: "old",
  };
  const next = makeRow({ name: "new", words: "new" }, old, true);
  assert.equal(next.row_id, old.row_id);
  assert.equal(next.trigger_words[0], "new");
  assert.equal(next.enabled, false);
  assert.equal(next.sha256, undefined);
  assert.equal(next.strength_clip, 0.8);
  assert.equal(makeRow({ name: "new" }, old, false).strength_clip, 1);
});

test("replacement preserves extensions and literal manual input", () => {
  const before = {
    row_id: "r",
    trigger_source: "manual",
    trigger_words: ["handwritten"],
    custom: { v: 1 },
    reader_rel_path: "old",
    costume: { name: "old" },
  };
  const after = makeRow({ name: "new" }, before, false);
  assert.deepEqual(after.custom, before.custom);
  assert.deepEqual(after.trigger_words, before.trigger_words);
  assert.equal(after.reader_rel_path, undefined);
  assert.equal(after.costume, undefined);
});

test("automatic words follow consecutive replacements, including legacy empty rows", () => {
  const legacy = {
    trigger_mode: "both",
    trigger_source: "manual",
    trigger_words: [],
  };
  const sky = makeRow({ name: "sky", words: "blue_sky" }, legacy, false);
  assert.deepEqual(sky.trigger_words, ["blue_sky"]);
  const night = makeRow({ name: "night", words: "stars" }, sky, false);
  assert.deepEqual(night.trigger_words, ["stars"]);
  assert.deepEqual(makeRow({ name: "empty" }, night, false).trigger_words, []);
  const typed = {
    ...night,
    trigger_source: "manual",
    trigger_words: "literal, text",
  };
  assert.equal(
    makeRow({ name: "sky", words: "cloud" }, typed, false).trigger_words,
    "literal, text",
  );
});
