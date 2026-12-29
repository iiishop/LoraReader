import { api } from "../../scripts/api.js";
import {
  words,
  join,
  segments,
  splitScene,
  mirrorsOriginal,
  appendLegacy,
  markedTerms,
  resolve,
  layers,
  toggle,
  clearMuted,
  outfit,
  costumes,
  cover,
  notes,
  choices,
  wear,
  gesture,
  wheelSteps,
} from "./lib/atelier.mjs";

const reader = () => window.LoraReaderComfy?.reader;
const session = () => reader()?.session?.session;
const name = (r) =>
  r.name
    .split(/[\\/]/)
    .pop()
    .replace(/\.safetensors$/i, "");
const modes = {
  both: "本体＋服装",
  core_only: "只要本体",
  costume_only: "仅衣词",
  manual: "手写",
};
const labels = { core_only: "本体", costume_only: "衣装", extra: "补充" };
const character = (r) =>
  !r || !["style", "lighting", "detail", "concept"].includes(r.role);
const link = document.createElement("link");
link.rel = "stylesheet";
link.href = new URL("./atelier.css", import.meta.url);
document.head.append(link);
function el(tag, text = "", cls = "") {
  const node = document.createElement(tag);
  node.className = cls;
  node.textContent = text;
  return node;
}
function button(text, fn, cls = "", disabled = false) {
  const b = el("button", text, cls);
  b.type = "button";
  b.onclick = fn;
  b.disabled = disabled;
  return b;
}
function check(parent, text, value, change) {
  const line = el("label"),
    input = el("input");
  input.type = "checkbox";
  input.checked = value;
  input.onchange = () => change(input.checked);
  line.append(input, document.createTextNode(text));
  parent.append(line);
}
async function get(url, signal) {
  const response = await api.fetchApi("/lorareader/v1/" + url, {
    cache: "no-store",
    signal,
  });
  if (!response.ok) throw Error("资料不可用");
  return response.json();
}
const catalogs = new WeakMap();
async function model(item, row, signal) {
  const token = session();
  let local = {},
    record;
  if (item.key) {
    try {
      local = await get("atelier/metadata?key=" + item.key, signal);
    } catch {}
  }
  if (token && !signal.aborted) {
    let cache = catalogs.get(signal);
    if (cache?.token !== token) {
      cache = { token, promise: reader().catalog() };
      catalogs.set(signal, cache);
    }
    const catalog = await cache.promise;
    record = catalog.items.find(
      (x) => x.status === "matched" && x.name === item.name,
    );
  }
  if (signal.aborted || session() !== token) throw Error("资料已变化");
  const data = { ...local, ...record?.config };
  const fallback = Array.isArray(data.costumes)
    ? data.costumes.find((c) => c?.name?.toLowerCase?.() === "default")?.prompt
    : undefined;
  const activation =
    item.words ?? data.activation_text ?? fallback ?? local.default_words;
  const core = Array.isArray(activation)
    ? words(activation)
    : typeof activation === "string"
      ? activation
      : [];
  const cards =
    data.costumes != null
      ? costumes(data.costumes)
      : (local.cards ?? costumes(row?.costumes ?? item.costumeOptions));
  const weight = Number(data.preferred_weight);
  const m =
    item.m ??
    (weight >= 0.1 && weight <= 1.5 && Number.isInteger(weight * 20)
      ? weight
      : 0.8);
  return {
    name: item.name,
    key: item.key,
    valid: () => token === session(),
    cards,
    pictures: local.pictures || [],
    rel: record?.rel_path,
    notes: item.notes || data.notes,
    core,
    m,
    c: item.c ?? m,
    extras: ["trained_words", "trigger_words", "custom_prompt"].flatMap((k) =>
      words(data[k]).map((term) => ({ term, k })),
    ),
  };
}
window.addEventListener("lorareader:gallery-detail", async ({ detail }) => {
  const { item, existing, signal, container, openAtelier } = detail;
  if (
    !item ||
    !character(existing) ||
    ["画风", "光影", "细节", "概念"].includes(item.category)
  )
    return;
  try {
    const source = await model(item, existing, signal);
    if (!container.isConnected || signal.aborted) return;
    const structured = source.cards.length || outfit(existing)?.prompt?.length;
    const title = structured
      ? "试衣间"
      : source.notes
        ? "从备注预览拆分"
        : "分层词源";
    if (!structured && !existing && !source.notes) return;
    const b = button(
      title,
      () => {
        if (!source.valid()) {
          b.remove();
          return;
        }
        openAtelier(source);
      },
      "edit",
    );
    container.append(b);
  } catch {}
});
function freeze(d) {
  if (d.prompt_mode !== undefined && d.prompt_mode !== "separate") {
    d.preserve_original_prompt = true;
    d.original_positive ||= d.positive ?? d.scene ?? "";
  }
  return d;
}
function atelier(detail) {
  const { node, apply, mode, rowId } = detail;
  const direct = mode === "costume";
  const base = freeze(structuredClone(detail.draft)),
    d = structuredClone(base);
  const dirty = () => JSON.stringify(d) !== JSON.stringify(base);
  const controller = new AbortController(),
    { signal } = controller;
  const dialog = el("dialog", "", "lr-atelier" + (direct ? " compact" : ""));
  dialog.setAttribute("aria-label", "Atelier 试衣间");
  const head = el("header"),
    main = el("main"),
    studio = el("section"),
    aside = el("aside"),
    diff = el("div", "", "delta"),
    foot = el("footer"),
    status = el("output");
  const sourceSelect = el("select");
  sourceSelect.setAttribute("aria-label", "衣装来源");
  const fan = el("div", "", "fan"),
    view = el("div", "", "hero"),
    caption = el("div", "", "caption"),
    actions = el("div", "", "actions"),
    hint = el("div", "", "hint");
  const closeButton = button("取消", cancel);
  const save = button(
    direct ? "应用到节点" : "更新图库草稿",
    submit,
    "primary",
  );
  head.append(
    el("strong", "Atelier　试衣间"),
    sourceSelect,
    button("选装", () => dialog.classList.remove("stack"), "tab"),
    button("组合", () => dialog.classList.add("stack"), "tab"),
  );
  studio.append(view, caption, fan, hint, actions);
  main.append(studio, aside);
  foot.append(status, closeButton, save);
  dialog.append(head, main, diff, foot);
  document.body.append(dialog);
  const anchor = document.activeElement;
  dialog.showModal();
  if (direct && anchor?.getBoundingClientRect) {
    const box = anchor.getBoundingClientRect();
    if (box.width && box.width < 600) {
      dialog.style.left =
        Math.max(12, Math.min(box.left, innerWidth - dialog.offsetWidth - 12)) +
        "px";
      dialog.style.top =
        Math.max(
          12,
          Math.min(box.bottom, innerHeight - dialog.offsetHeight - 12),
        ) + "px";
    }
  }
  const rows = d.rows;
  let models = detail.models || [],
    source,
    cards = [],
    focus = 0,
    drag,
    busy = false,
    ticket = 0,
    large = false,
    legacyPending = false,
    split = false;
  const initial = rows.find((r) => r.row_id === rowId);
  let receiver =
    !direct && rows.filter(isCharacter).length > 1
      ? undefined
      : initial?.row_id;
  const target = () => rows.find((r) => r.row_id === receiver);
  const lookup = () => rows.find((r) => r.name === source?.name);
  const card = () => cards[focus];
  const guarded = () => busy || !source || !source.valid();
  const message = (text) => (status.textContent = text);
  const urls = new Set();
  function release() {
    urls.forEach((url) => URL.revokeObjectURL(url));
    urls.clear();
  }
  function close() {
    controller.abort();
    release();
    dialog.close();
    dialog.remove();
    if (anchor?.isConnected) anchor.focus({ preventScroll: true });
  }
  function cancel() {
    if (busy) return;
    if (large) {
      zoom(false);
      return;
    }
    if (!dirty() || confirm("放弃本次试衣间草稿？")) close();
  }
  dialog.oncancel = (e) => {
    e.preventDefault();
    cancel();
  };
  dialog.onwheel = (e) => e.stopPropagation();
  dialog.onkeydown = (e) => {
    e.stopPropagation();
    if (e.isComposing) return;
    if (e.key === "Escape") {
      e.preventDefault();
      cancel();
      return;
    }
    if (e.target.closest("input,select,textarea,aside,footer,.actions")) return;
    if (["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(e.key)) {
      e.preventDefault();
      pick(focus + (/Left|Up/.test(e.key) ? -1 : 1), true);
    } else if (
      e.key === "Enter" &&
      (e.target === dialog || fan.contains(e.target) || view.contains(e.target))
    ) {
      e.preventDefault();
      if (fan.contains(e.target))
        pick([...fan.children].indexOf(e.target.closest("button")));
      dress("both");
    }
  };
  window.addEventListener(
    "blur",
    () => {
      drag = null;
      hint.textContent = "";
    },
    { signal },
  );
  const token = session();
  let lastScale = window.app?.canvas?.ds?.scale;
  const timer = setInterval(() => {
    if (token !== session() || (detail.node?.graph === null && direct)) {
      close();
      return;
    }
    dialog.classList.toggle(
      "stable",
      window.visualViewport?.scale !== 1 ||
        lastScale !== window.app?.canvas?.ds?.scale ||
        !!window.app?.canvas?.dragging_canvas,
    );
    lastScale = window.app?.canvas?.ds?.scale;
  }, 250);
  signal.addEventListener("abort", () => clearInterval(timer));
  async function submit() {
    if (guarded() || save.disabled || signal.aborted) return;
    busy = true;
    dialog.inert = true;
    try {
      // Check the actual bound library again before accepting a frozen draft.
      if (token) await reader().catalog();
      if (signal.aborted || !dialog.open || token !== session())
        throw Error("连接已变化，请重新打开");
      await apply(structuredClone(d), dialog);
      close();
    } catch (error) {
      message(error.message || "未应用，请核对后重试");
    } finally {
      busy = false;
      dialog.inert = false;
    }
  }
  function zoom(value) {
    large = value;
    dialog.classList.toggle("large", large);
    if (!value) fan.children[focus]?.focus({ preventScroll: true });
  }
  function image(c) {
    const frame = el("span", "", "photo");
    const url = c.url;
    if (url) {
      const img = el("img");
      img.alt = c.name;
      img.draggable = false;
      img.onerror = () => (frame.textContent = "缺少封面");
      img.src = url;
      frame.append(img);
    } else frame.textContent = c.ref ? "缺少封面" : "暂无图片";
    return frame;
  }
  async function pictures(current, id) {
    let items = [];
    if (current.rel) {
      try {
        items = (await reader().previews(current.rel)).items;
      } catch {
        return;
      }
    }
    if (id !== ticket || signal.aborted || guarded()) return;
    const names = current.rel ? items.map((i) => i.filename) : current.pictures;
    for (const c of cards) {
      const i = cover(c.ref, names);
      if (i < 0 || id !== ticket || signal.aborted || guarded()) continue;
      try {
        if (current.rel) {
          const blob = await reader().image(
            current.rel,
            names[i],
            items[i].image_id,
          );
          if (id !== ticket || signal.aborted || guarded()) return;
          c.url = URL.createObjectURL(blob);
          urls.add(c.url);
        } else
          c.url = api.apiURL(
            "/lorareader/v1/gallery/thumb?key=" + current.key + "&index=" + i,
          );
        fan.children[cards.indexOf(c)]
          ?.querySelector(".photo")
          ?.replaceWith(image(c));
        if (c === card()) view.replaceChildren(image(c));
      } catch {}
    }
  }
  function pick(i, moveFocus = false, center = true) {
    if (!cards.length) return;
    focus = Math.min(cards.length - 1, Math.max(i, 0));
    const c = card();
    [...fan.children].forEach((b, n) => {
      b.classList.toggle("chosen", n === focus);
      b.setAttribute("aria-pressed", String(n === focus));
      b.style.setProperty(
        "--turn",
        Math.min(2, Math.max(-2, n - focus)) * 6 + "deg",
      );
      b.tabIndex = n === focus ? 0 : -1;
    });
    const b = fan.children[focus];
    if (center)
      fan.scrollLeft = b.offsetLeft - (fan.clientWidth - b.offsetWidth) / 2;
    if (moveFocus) b.focus({ preventScroll: true });
    view.replaceChildren(image(c));
    caption.replaceChildren(
      el("strong", c.name + "　" + (focus + 1) + " / " + cards.length),
      el(
        "p",
        words(c.prompt ?? lookup()?.trigger_words ?? source.core).join(", ") ||
          "无自动词",
      ),
    );
    drawActions();
  }
  view.onclick = () => zoom(!large);
  view.tabIndex = 0;
  view.setAttribute("aria-label", "查看大图");
  const steps = wheelSteps();
  fan.onwheel = (e) => {
    if (e.ctrlKey) return;
    e.preventDefault();
    const dy = Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY;
    const step = steps(
      dy * (e.deltaMode === 1 ? 16 : e.deltaMode ? fan.clientWidth : 1),
      e.timeStamp,
    );
    if (step) pick(focus + step, true);
  };
  function drawFan() {
    fan.replaceChildren();
    cards.forEach((c, i) => {
      const b = button("", () => {
        pick(i, false, false);
        zoom(true);
      });
      b.append(image(c), el("span", (i ? i + " · " : "") + c.name));
      b.ondblclick = () => {
        pick(i);
        dress("both");
      };
      b.onpointerdown = (e) => {
        if (e.button || !e.isPrimary) return;
        drag = { x: e.clientX, y: e.clientY, id: e.pointerId };
        b.setPointerCapture(e.pointerId);
      };
      function intent(e) {
        return drag?.id === e.pointerId
          ? gesture(e.clientX - drag.x, e.clientY - drag.y)
          : null;
      }
      b.onpointermove = (e) => {
        if (!drag) return;
        const way = intent(e);
        hint.textContent = way ? "松开穿上 · " + modes[way] : "";
      };
      b.onpointerup = (e) => {
        if (drag?.id !== e.pointerId) return;
        const way = intent(e);
        if (Math.hypot(e.clientX - drag.x, e.clientY - drag.y) > 5) {
          const stop = (event) => {
            event.stopImmediatePropagation();
            event.preventDefault();
          };
          b.addEventListener("click", stop, { capture: true, once: true });
          setTimeout(() => b.removeEventListener("click", stop, true), 0);
        }
        drag = null;
        hint.textContent = "";
        if (way) {
          pick(i);
          dress(way);
        }
      };
      b.onlostpointercapture = b.onpointercancel = () => {
        drag = null;
        hint.textContent = "";
      };
      fan.append(b);
    });
    pick(focus);
  }
  function selectSource(next) {
    source = next;
    zoom(false);
    sourceSelect.value = next.name;
    const r = lookup(),
      old = outfit(r);
    const candidates = next.cards.length ? next.cards : notes(next.notes);
    cards = [{ name: "本体" }, ...candidates];
    aside.inert = false;
    dialog.classList.toggle(
      "plain",
      !candidates.length && !old?.prompt?.length,
    );
    head.firstChild.textContent =
      next.cards.length || old?.prompt?.length
        ? "Atelier　试衣间"
        : candidates.length
          ? "从备注预览拆分"
          : "分层词源";
    focus = 0;
    if (old && words(old.prompt).length) {
      const same = cards.flatMap((c, i) =>
        c.name === old.name &&
        JSON.stringify(c.prompt) === JSON.stringify(old.prompt) &&
        (c.ref ?? null) === (old.preview ?? null)
          ? [i]
          : [],
      );
      if (same.length === 1 && !r.copied_costume) focus = same[0];
      else {
        focus = cards.length;
        cards.push({
          ...old,
          name: old.name + " · 已存副本",
          ref: null,
          frozen: true,
        });
        message("以已存副本为准，重排或同名候选请手动核对");
      }
    }
    if (
      !receiver &&
      rows.filter(isCharacter).length === 1 &&
      rows.filter(character).length === 1 &&
      mode !== "copy-costume"
    )
      receiver = rows.find(isCharacter).row_id;
    drawFan();
    render();
    if (cards.length > 1) fan.children[focus]?.focus({ preventScroll: true });
    pictures(next, ticket);
  }
  function isCharacter(r) {
    return (
      character(r) &&
      (r.role === "character" ||
        r.costumes?.length ||
        outfit(r) ||
        r.name === source?.name ||
        r === initial ||
        r.role === "other" ||
        r.role === "unclassified")
    );
  }
  async function load(item) {
    const id = ++ticket;
    release();
    drag = null;
    source = null;
    aside.inert = true;
    zoom(false);
    cards = [];
    fan.replaceChildren();
    actions.replaceChildren();
    caption.replaceChildren();
    view.textContent = "读取衣装…";
    save.disabled = true;
    try {
      const next = await model(
        item,
        rows.find((r) => r.name === item.name),
        signal,
      );
      if (signal.aborted || id !== ticket) return;
      selectSource(next);
    } catch {
      if (id === ticket) message("资料变化，请重新打开");
    }
  }
  function core(r) {
    if (
      r.trigger_words == null ||
      (r.trigger_source === "gallery" &&
        !words(r.trigger_words).length &&
        models.find((m) => m.name === r.name)?.words == null &&
        !d.excluded_terms?.some(
          (x) => x?.row_id === r.row_id && x.layer === "core_only",
        ))
    ) {
      r.trigger_words = source.core;
      r.trigger_source = "reader";
    }
  }
  function wardrobe(r) {
    if (!r.role || r.role === "other" || r.role === "unclassified")
      r.role = "character";
    core(r);
  }
  function changed(text, costumeChange = false) {
    if (d.preserve_original_prompt && costumeChange)
      legacyPending = words(outfit(target())?.prompt).length
        ? target()?.row_id
        : false;
    zoom(false);
    message(text);
    render();
  }
  function dress(way) {
    if (guarded() || dialog.classList.contains("plain")) return;
    const r = target();
    if (!r || r !== lookup() || r.locked) {
      message(
        !r
          ? "请先选定接收者"
          : r.locked
            ? "请先解锁"
            : "请使用复制描述或换掉当前角色",
      );
      return;
    }
    const c = card();
    if (!c.prompt && way === "costume_only") {
      message("请先选一件服装");
      return;
    }
    wardrobe(r);
    if (!c.frozen) wear(d, r, c, way);
    else r.trigger_mode = way;
    changed(modes[way] + " · 已更新草稿", true);
  }
  function newRow(previous) {
    const r = {
      ...previous,
      row_id: previous?.row_id ?? crypto.randomUUID(),
      name: source.name,
      role: "character",
      enabled: previous?.enabled ?? true,
      locked: false,
      strength_model: source.m,
      strength_clip: source.c,
      linked: source.m === source.c,
      trigger_words: source.core,
      trigger_mode: "both",
      trigger_source: "gallery",
      reader_rel_path: source.rel ?? null,
    };
    for (const key of [
      "sha256",
      "costume",
      "costumes",
      "costume_words",
      "copied_costume",
      "extra_triggers",
      "preferred_weight_hint",
      "strength_schedule",
    ])
      delete r[key];
    return r;
  }
  function replace(keep) {
    const r = target();
    if (!r || r.locked || lookup() || guarded()) return;
    const next = newRow(r);
    function commit() {
      clearMuted(d, r);
      rows.splice(rows.indexOf(r), 1, next);
    }
    if (keep) copy({ ...outfit(r) }, r, next, commit);
    else {
      commit();
      changed("已换人 · 使用新本体和建议权重", true);
    }
  }
  function copy(c, from, r, replaceRow) {
    if (!r || r.locked || guarded()) return;
    const panel = el("dialog", "", "lr-atelier sheet");
    panel.setAttribute(
      "aria-label",
      replaceRow ? "换人并保留衣装描述" : "复制衣装描述",
    );
    const selected = new Set();
    if (replaceRow) {
      panel.append(
        el("strong", "换人并保留衣装描述"),
        el(
          "p",
          `第 ${rows.indexOf(from) + 1} 行由 ${name(from)} 换为 ${name(r)}，沿用勾选的${c.name || "衣装"}词。`,
        ),
        el(
          "p",
          `新本体 · ${words(r.trigger_words).join(", ") || "无"}　M ${r.strength_model} / C ${r.strength_clip}`,
        ),
      );
    } else {
      panel.append(
        el("strong", "复制衣装描述 → " + name(r)),
        el(
          "p",
          "将替换 " +
            (outfit(r)?.name || "本体") +
            " · 保留本体 " +
            words(r.trigger_words).join(", "),
        ),
        el("p", "不会新增 " + from.name + " · 仅借用文字，效果待验证"),
      );
      if (rows.some((x) => x.name === from.name && x.enabled))
        panel.append(
          el("p", "来源模型已启用，仍可能干扰身份、发型和画风", "warn"),
        );
    }
    panel.append(
      el("small", "未分类词请逐项核对。本体同词、专用符及标注词默认不选。"),
    );
    const list = choices(c, [
      ...words(from.trigger_words),
      ...words(from.core),
      ...words(source.name === from.name ? source.core : []),
    ]);
    const ok = button(
      replaceRow ? "确认换人" : "确认复制",
      () => {
        if (!selected.size || guarded()) return;
        replaceRow?.();
        wear(
          d,
          r,
          c,
          "both",
          c.source || from.name,
          list.map((x) => x.term).filter((x) => selected.has(x)),
        );
        r.role = "character";
        panel.close();
        changed(
          replaceRow
            ? "已换人，沿用勾选的衣装词，效果待验证"
            : "仅借用文字，效果待验证",
          true,
        );
      },
      "primary",
    );
    for (const x of list) {
      if (x.selected) selected.add(x.term);
      const line = el("div", "", "line");
      check(line, x.term, x.selected, (on) => {
        on ? selected.add(x.term) : selected.delete(x.term);
        ok.disabled = !selected.size;
      });
      const mark = el("select");
      mark.setAttribute("aria-label", "标注 " + x.term);
      for (const label of ["未分类", "身份", "发型", "眼色"])
        mark.add(new Option(label));
      mark.selectedIndex = c.tags?.get(x.term) ?? 0;
      mark.onchange = () => {
        (c.tags ??= new Map()).set(x.term, mark.selectedIndex);
        const marked = new Set(markedTerms(c));
        if (mark.selectedIndex) {
          marked.add(x.term);
          line.querySelector("input:checked")?.click();
        } else marked.delete(x.term);
        c.marked = [...marked];
      };
      line.append(mark);
      panel.append(line);
    }
    ok.disabled = !selected.size;
    panel.append(
      button("取消", () => panel.close()),
      ok,
    );
    dialog.append(panel);
    panel.onkeydown = (e) => e.stopPropagation();
    panel.onclose = () => panel.remove();
    panel.showModal();
  }
  function drawActions() {
    const r = target(),
      own = lookup(),
      c = card();
    actions.replaceChildren();
    if (!c || dialog.classList.contains("plain")) return;
    if (own === r && r) {
      for (const way of ["both", "costume_only"])
        actions.append(
          button(
            modes[way],
            () => dress(way),
            way === "both" ? "primary" : "",
            r.locked || (!c.prompt && way === "costume_only"),
          ),
        );
    } else {
      if (c.prompt)
        actions.append(
          button(
            "复制描述到当前角色",
            () => copy(c, own || source, r),
            "primary",
            !r || r.locked,
          ),
        );
      if (!own) {
        actions.append(
          button("换掉当前角色", () => replace(false), "", !r || r.locked),
        );
        if (outfit(r)?.prompt?.length)
          actions.append(
            button("保留原衣装描述", () => replace(true), "", r.locked),
          );
        actions.append(
          button(rows.length ? "另加一行" : "加入", () => {
            const added = newRow();
            rows.push(added);
            receiver = added.row_id;
            changed("已加入草稿，选择衣装后穿上");
          }),
        );
      }
    }
    if (c.prompt)
      actions.append(
        button("复制衣词", async () => {
          try {
            await navigator.clipboard.writeText(words(c.prompt).join(", "));
            message("已复制衣词");
          } catch {
            message("剪贴板不可用，请选择文本复制");
          }
        }),
      );
  }
  function legacy(box) {
    const original = d.original_positive || "";
    box.append(el("strong", "保留原文"), el("p", original));
    const r = rows.find((x) => x.row_id === legacyPending),
      extra = words(outfit(r)?.prompt);
    box.append(
      button(
        "本次追加所选衣词",
        () => {
          appendLegacy(d, extra);
          legacyPending = false;
          changed("已追加衣词，原文保留");
        },
        "",
        !extra.length || !legacyPending || r?.locked,
      ),
    );
    box.append(
      button("拆分为分层配方", () => {
        split = true;
        render();
      }),
    );
    if (!split) return;
    if (d.scene && !mirrorsOriginal(d))
      box.append(el("p", "独立手写场景将原样保留 · " + d.scene));
    const matches = layers(d),
      parts = segments(original),
      selected = new Set();
    box.append(el("p", "仅迁出逐项确认的精确匹配。其余原文保留。"));
    parts.forEach((x, i) => {
      if (matches.has(x.raw.trim()))
        check(box, x.raw, false, (on) =>
          on ? selected.add(i) : selected.delete(i),
        );
    });
    box.append(
      button("确认拆分", () => {
        d.scene = splitScene(d, selected);
        delete d.atelier_scene_mirror_length;
        d.preserve_original_prompt = false;
        d.prompt_mode = "separate";
        legacyPending = false;
        changed("已拆分，请核对执行文本");
      }),
    );
  }
  function render() {
    const r = target();
    const open = [...aside.querySelectorAll("details")].map((x) => x.open);
    const scroll = aside.scrollTop;
    aside.replaceChildren(el("strong", "当前组合　" + rows.length));
    rows.forEach((row, i) => {
      const label =
        i +
        1 +
        "　" +
        name(row) +
        (row.locked ? " · 锁定" : row.enabled ? "" : " · 停用") +
        "　" +
        (outfit(row)?.name || "");
      const b = button(
        label,
        () => {
          receiver = row.row_id;
          render();
        },
        row === r ? "selected" : "",
        !isCharacter(row),
      );
      b.classList.add("member");
      aside.append(b);
    });
    if (!r && rows.length) aside.append(el("p", "请先选定接收者", "warn"));
    if (rows.filter(isCharacter).length > 1)
      aside.append(el("small", "多角色共用全局条件，可能串色。"));
    if (r) {
      aside.append(
        el("h3", "接收者 · " + name(r)),
        el(
          "p",
          "M " +
            r.strength_model +
            "　 C " +
            r.strength_clip +
            "　" +
            (r.locked ? "请先解锁" : modes[r.trigger_mode ?? "both"]),
        ),
      );
      for (const [key, label] of Object.entries(modes)) {
        if (
          dialog.classList.contains("plain") &&
          ["core_only", "costume_only"].includes(key)
        )
          continue;
        aside.append(
          button(
            dialog.classList.contains("plain") && key === "both"
              ? "自动词"
              : label,
            () => {
              r.trigger_mode = key;
              changed("已更新方式");
            },
            (r.trigger_mode ?? "both") === key ? "selected" : "",
            r.locked,
          ),
        );
      }
      if (r === lookup() && !r.locked) {
        const list = el("details");
        list.append(
          el("summary", "词源与可选补充"),
          el("p", "冻结本体 · " + (words(r.trigger_words).join(", ") || "空")),
        );
        list.append(
          button("使用资料中的本体词", () => {
            clearMuted(d, r, "core_only");
            r.trigger_words = source.core;
            r.trigger_source = "reader";
            changed("本体词已更新");
          }),
        );
        for (const { term, k } of source.extras) {
          check(
            list,
            k + " · " + term,
            words(r.extra_triggers).includes(term),
            (on) => {
              r.extra_triggers = on
                ? [...words(r.extra_triggers), term]
                : words(r.extra_triggers).filter((x) => x !== term);
              changed("已更新补充词");
            },
          );
        }
        if (source.extras.length)
          list.append(
            button("按 Naiba 方式取词", () => {
              r.extra_triggers = [...new Set(source.extras.map((x) => x.term))];
              changed("本次取词，请核对增删差异");
            }),
          );
        aside.append(list);
      }
    }
    if (!dialog.classList.contains("plain"))
      aside.append(
        el(
          "small",
          "仅衣词仍加载本行模型，复制描述只借文字。锁定配置不保证脸或构图不变。",
        ),
      );
    const before = resolve(base),
      after = resolve(d);
    if (d.preserve_original_prompt) legacy(aside);
    else {
      const list = el("details");
      list.append(
        el("summary", "自动词 · " + after.terms.size + "　查看全部出处"),
      );
      const origin = (s) => rows.find((x) => x.row_id === s.row_id);
      for (const [term, sources] of after.terms) {
        list.append(
          el("p", term),
          button("复制到手写区", () => {
            d.scene = join(d.scene, term);
            changed("已追加到手写区");
          }),
        );
        for (const s of sources)
          list.append(
            button(
              "关闭 " + name(origin(s)) + " · " + labels[s.layer],
              () => {
                toggle(d, s);
                changed("已关闭单处来源");
              },
              "",
              origin(s).locked,
            ),
          );
      }
      for (const s of d.excluded_terms || [])
        if (s?.term && origin(s)?.name === s.name)
          list.append(
            button(
              "恢复 " + s.term + " · " + labels[s.layer],
              () => {
                toggle(d, s);
                changed("已恢复");
              },
              "",
              origin(s).locked,
            ),
          );
      aside.append(list);
    }
    const tagged = /<lora:[^>]+>/i.test(after.positive);
    if (tagged)
      aside.append(
        el(
          "p",
          "兼容文本 · " +
            after.positive +
            "　旧 WebUI 标签需手动处理，避免重复加载",
          "warn",
        ),
      );
    aside.append(
      el("h3", "执行正向"),
      el("p", after.positive || "无"),
      el("h3", "负向"),
      el("p", after.negative || "无"),
    );
    if (
      node?.inputs?.some(
        (i) => ["scene_in", "negative_in"].includes(i.name) && i.link != null,
      )
    )
      aside.append(el("small", "外接文本入队后确定"));
    const minus = [...before.terms.keys()].filter((t) => !after.terms.has(t));
    const plus = [...after.terms.keys()].filter((t) => !before.terms.has(t));
    if (
      d.preserve_original_prompt &&
      d.original_positive !== base.original_positive
    )
      plus.push(
        d.original_positive
          .slice(base.original_positive.length)
          .replace(/^, /, ""),
      );
    for (const row of rows) {
      const prior = base.rows.find((x) => x.row_id === row.row_id);
      if (row.name === prior?.name) continue;
      if (prior) minus.unshift(prior.name);
      plus.unshift(
        row.name + " · M " + row.strength_model + " / C " + row.strength_clip,
      );
    }
    const kept = words(d.scene).filter(
      (t) => minus.includes(t) || after.terms.has(t),
    );
    diff.replaceChildren();
    for (const [title, text] of [
      ["本次会移除", minus.join(", ")],
      ["本次会加入", plus.join(", ")],
      [
        "受保护",
        kept.length
          ? "手写区仍保留 " + kept.join(", ")
          : "手写原文、负向、锁定行",
      ],
    ]) {
      const column = el("div");
      column.append(el("b", title), el("p", text || "无"));
      diff.append(column);
    }
    if (legacyPending) message("请选择追加衣词或拆分原文");
    else if (!dirty()) message("仅预览 · 画布仍执行上次应用的组合");
    aside.querySelectorAll("details").forEach((x, i) => (x.open = !!open[i]));
    aside.scrollTop = scroll;
    save.disabled = !dirty() || legacyPending || guarded();
    drawActions();
  }
  async function start() {
    save.disabled = true;
    if (!models.length) {
      try {
        models = await get("gallery/models", signal);
      } catch {
        models = [];
      }
    }
    if (signal.aborted) return;
    for (const r of rows)
      if (!models.some((x) => x.name === r.name))
        models = [...models, { name: r.name }];
    for (const item of models) {
      if (
        !character(rows.find((x) => x.name === item.name)) ||
        ["画风", "光影", "细节", "概念"].includes(item.category)
      )
        continue;
      sourceSelect.add(new Option(item.name, item.name));
    }
    sourceSelect.onchange = () =>
      load(models.find((x) => x.name === sourceSelect.value));
    if (detail.source?.valid?.()) selectSource(detail.source);
    else if (initial) await load(models.find((x) => x.name === initial.name));
    else message("目标行已不存在");
  }
  start();
}
window.addEventListener("lorareader:open-atelier", (e) => {
  if (!e.detail?.draft || !e.detail.apply) return;
  const row = e.detail.draft.rows.find((r) => r.row_id === e.detail.rowId);
  if (!character(row) || (!row && e.detail.rowId)) return;
  e.preventDefault();
  if (!document.querySelector("dialog.lr-atelier[open]")) atelier(e.detail);
});
