import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";

const css = document.createElement("link");
css.rel = "stylesheet";
css.href = new URL("./loader.css", import.meta.url);
document.head.append(css);

const roles = {
  character: "角色",
  style: "画风",
  concept: "概念",
  detail: "细节",
  lighting: "光影",
  other: "其他",
  unclassified: "未分类",
};
const id = () => crypto.randomUUID();
const clone = (value) => JSON.parse(JSON.stringify(value));
const valid = (n) => Number.isFinite(n) && Math.abs(n) <= 100;
const active = (r) =>
  r.enabled &&
  !!(r.strength_model || r.strength_clip || r.strength_schedule?.enabled);
const short = (r) =>
  r.name
    .split(/[\\/]/)
    .pop()
    .replace(/\.[^.]+$/, "");
const triggerText = (row) =>
  Array.isArray(row.trigger_words)
    ? row.trigger_words.join(", ")
    : (row.trigger_words ?? "");
function el(tag, cls = "", label = "") {
  const element = document.createElement(tag);
  element.className = cls;
  element.textContent = label;
  return element;
}
function button(label, fn, cls = "", title = label) {
  const b = el("button", cls, label);
  b.title = title;
  b.onclick = fn;
  return b;
}
function popup(title) {
  const d = el("dialog", "lr-dialog");
  const close = () => d.close();
  d.append(el("h3", "", title));
  d.onclose = () => d.remove();
  document.body.append(d);
  d.showModal();
  const error = el("div", "lr-warning");
  const actions = el("div", "lr-line");
  function action(label, fn, primary = false) {
    const b = button(
      label,
      async () => {
        b.disabled = true;
        try {
          await fn();
          close();
        } catch (e) {
          error.textContent = e.message;
          b.disabled = false;
        }
      },
      primary ? "lr-action lr-grow" : "",
    );
    actions.append(b);
    return b;
  }
  function field(label, value, options) {
    const wrap = el("label", "", label);
    const input = el(options ? "select" : "textarea");
    if (options)
      for (const [key, name] of Object.entries(options))
        input.add(new Option(name, key));
    input.value = value ?? "";
    wrap.append(input);
    d.append(wrap);
    return input;
  }
  return {
    d,
    action,
    field,
    finish() {
      action("取消", close);
      d.append(error, actions);
    },
  };
}
async function hash(name, force = false) {
  const res = await api.fetchApi("/lorareader/v1/bind", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name, force }),
  });
  if (!res.ok) throw Error("文件核对失败 · " + name);
  return (await res.json()).sha256;
}
function check(current, next, unlock) {
  if (
    next.schema_version !== 1 ||
    !["native", "naiba_visual"].includes(next.engine) ||
    !Array.isArray(next.rows)
  )
    throw Error("仅支持版本 1 原生或 Naiba Visual");
  current.rows.forEach((r, i) => {
    if (
      r.locked &&
      JSON.stringify({ ...r, locked: r.row_id !== unlock }) !==
        JSON.stringify(next.rows[i])
    )
      throw Error("请先解锁第 " + (i + 1) + " 行");
  });
  const ids = new Set(),
    names = new Set(),
    hashes = new Set();
  for (const r of next.rows) {
    if (
      !r.name ||
      !r.row_id ||
      ids.has(r.row_id) ||
      names.has(r.name) ||
      (r.sha256 && hashes.has(r.sha256))
    )
      throw Error("重复或无效的行 · " + r.name);
    if (
      typeof r.enabled !== "boolean" ||
      !valid(r.strength_model) ||
      !valid(r.strength_clip) ||
      (r.strength_schedule != null &&
        typeof r.strength_schedule.enabled !== "boolean")
    )
      throw Error("请检查开关、M/C 或曲线 · " + r.name);
    ids.add(r.row_id);
    names.add(r.name);
    hashes.add(r.sha256);
  }
}

function install(node) {
  const original = node.widgets.find((w) => w.name === "snapshot");
  const root = el("div", "lr-editor");
  // The DOM overlay is a sibling of the canvas. Forward unclaimed wheel gestures.
  root.addEventListener(
    "wheel",
    (event) => {
      if (
        !event.defaultPrevented &&
        !(
          event.target.tagName === "TEXTAREA" &&
          event.target === document.activeElement
        )
      )
        app.canvas.processMouseWheel(event);
    },
    { passive: false },
  );
  let raw = JSON.stringify({
      ...JSON.parse(original.value),
      snapshot_id: id(),
    }),
    expanded = false,
    folded = false,
    temporary = null,
    queued = null,
    height = 80,
    drag;
  node.removeWidget(original);
  const slot = node.inputs.findIndex((s) => s.name === "snapshot");
  if (slot >= 0) node.removeInput(slot);
  node.color = "#274e7c";
  node.bgcolor = "#282b32";
  const read = () => JSON.parse(raw);
  const widget = node.addDOMWidget("snapshot", "LR_STACK", root, {
    getValue: () => raw,
    setValue: (v) => {
      if (typeof v === "string" && v !== raw) {
        raw = v;
        temporary = null;
        render();
      }
    },
    getMinHeight: () => height,
    getMaxHeight: () => height,
    hideOnZoom: false,
  });
  // The Parameters panel writes its own measured width to this shared widget.
  // Keep the canvas overlay sized to this node, including after a resize.
  Object.defineProperty(widget, "width", {
    configurable: true,
    get: () => node.size[0],
    set: () => {}, // Sidebar geometry does not define canvas geometry.
  });
  let checking = null,
    submitted = null;
  // Only queue serialization can consume a trial. Save/export always reads raw.
  widget.beforeQueued = () => {
    queued = null;
    if (!temporary && !checking && submitted === null) return;
    const doc = read();
    submitted = checking
      ? doc.rows
          .filter((r) => included(r) && active(r))
          .map(short)
          .join("、") || "无"
      : null;
    for (const row of doc.rows) if (!included(row)) row.enabled = false;
    queued = JSON.stringify(doc);
    temporary = null;
    render();
  };
  widget.serializeValue = () => {
    const value = queued ?? raw;
    queued = null;
    return value;
  };
  function included(r) {
    return (
      r.locked ||
      !temporary ||
      (temporary.solo ? r.row_id === temporary.key : r.row_id !== temporary.key)
    );
  }
  function commit(next, unlock, focus) {
    check(read(), next, unlock);
    node.graph?.beforeChange(node);
    raw = JSON.stringify({ ...next, snapshot_id: id() });
    temporary = null;
    render(focus);
    node.graph?.afterChange(node);
    // An async apply can finish after the host's mouseup history capture.
    // Record the committed snapshot now. The host deduplicates identical states.
    app.extensionManager?.workflow?.activeWorkflow?.changeTracker?.captureCanvasState?.();
    node.setDirtyCanvas(true, true);
  }
  function change(fn, unlock, focus) {
    const doc = read();
    try {
      fn(doc);
      commit(doc, unlock, focus);
    } catch (e) {
      alert(e.message);
    }
  }
  function session(mode, rowId) {
    const base = raw;
    const previous = new Map(read().rows.map((row) => [row.row_id, row]));
    const byName = new Map(
      [...previous.values()].map((row) => [row.name, row]),
    );
    const draft = read();
    function ensureCurrent(dialog) {
      if (dialog && !dialog.open) throw Error("草稿已关闭");
      if (raw !== base || !node.graph)
        throw Error("节点已变化，请重新打开草稿");
    }
    async function apply(value, dialog) {
      const next = clone(value);
      const confirmed = [];
      for (const r of next.rows) {
        r.row_id ||= id();
        const old = previous.get(r.row_id);
        const targeted = rowId && (mode === "rebind" || mode === "replace");
        // Repair one stale file at a time. Execution still checks every active row.
        if (
          targeted &&
          rowId !== r.row_id &&
          old?.sha256 &&
          JSON.stringify(old) === JSON.stringify(r)
        )
          continue;
        const selected =
          (targeted && rowId === r.row_id) ||
          ((mode === "add" || mode === "replace") &&
            (!old || old.name !== r.name));
        // A newly selected file has an identity even while switched off.
        // Unrelated edits must not require resolving disabled missing files.
        const prior = byName.get(r.name);
        const proposed =
          mode === "recipe" && prior && r.sha256 && r.sha256 !== prior.sha256;
        if (!r.enabled && !selected && !proposed) {
          if (prior?.sha256 && r.sha256 !== prior.sha256)
            throw Error("停用行须保留原绑定 · " + r.name);
          continue;
        }
        const actual = await hash(r.name, Boolean(selected || proposed));
        ensureCurrent(dialog);
        if (
          (r.sha256 && r.sha256 !== actual) ||
          (prior?.sha256 && prior.sha256 !== actual && !selected && !proposed)
        )
          throw Error("文件已变化，请明确替换 · " + r.name);

        // The recipe event carries a draft, not proof of user consent.
        const needsConfirmation = prior
          ? prior.sha256 !== actual
          : !selected && !r.sha256;
        if (needsConfirmation) {
          const message = prior?.sha256
            ? "确认同名文件重绑？\n" +
              r.name +
              "\n原 SHA256 " +
              prior.sha256 +
              "\n新 SHA256 " +
              actual
            : "无法验证原文件。确认绑定当前文件？\n" +
              r.name +
              "\nSHA256 " +
              actual;
          if (!confirm(message))
            throw new DOMException(
              "已取消本次重绑，节点仍用原绑定",
              "AbortError",
            );
          confirmed.push(r);
        }
        if (prior?.sha256 && prior.sha256 !== actual) r.reader_rel_path = null;
        r.sha256 = actual;
      }
      // A file may have changed while the user reviewed this or another row.
      for (const row of confirmed) {
        ensureCurrent(dialog);
        if ((await hash(row.name, true)) !== row.sha256)
          throw Error("确认后文件已变化，请重新核对 · " + row.name);
      }
      ensureCurrent(dialog);
      commit(next);
    }
    const detail = { node, mode, rowId, draft, apply, graph: node.graph };
    return {
      detail,
      open: (name) =>
        !window.dispatchEvent(
          new CustomEvent("lorareader:open-" + name, {
            detail,
            cancelable: true,
          }),
        ),
    };
  }
  async function library(mode = "add", rowId) {
    const { detail, open } = session(mode, rowId);
    if (open("library")) return;
    const { draft, apply } = detail;
    const i = draft.rows.findIndex((r) => r.row_id === rowId);
    const old = draft.rows[i];
    if (mode === "detail") return edit(i);
    const box = popup(
      mode === "add" ? "添加 LoRA · 草稿" : "替换第 " + (i + 1) + " 行 · 草稿",
    );
    const list = box.field("已注册文件", old?.name, {});
    const hint = el("small");
    if (old) box.d.append(hint);
    const words = box.field("触发词（可留空）", "");
    let wordsBaseline;
    const keep =
      old && box.field("权重", "keep", { keep: "沿用原值", new: "默认 0.80" });
    function defaults() {
      if (!old) return;
      const same = list.value === old.name;
      hint.textContent = same
        ? "同路径重绑 · 默认保留触发词、衣装与权重"
        : "换成另一模型 · 清除旧词与衣装，默认重置权重";
      words.value = same ? triggerText(old) : "";
      // Compare DOM values because textareas normalize CRLF and CR to LF.
      wordsBaseline = words.value;
      keep.value = same ? "keep" : "new";
    }
    list.onchange = defaults;
    if (old) words.disabled = keep.disabled = true;
    const ok = box.action(
      "应用到节点",
      async () => {
        const name = list.value;
        if (!name) throw Error("请选择文件");
        const next = clone(draft);
        const same = name === old?.name;
        const row = next.rows[i] ?? {
          row_id: id(),
          enabled: true,
          locked: false,
        };
        row.sha256 = null;
        if (!same) {
          Object.assign(row, {
            name,
            reader_rel_path: null,
            extra_triggers: [],
            costume: null,
            copied_costume: null,
            preferred_weight_hint: null,
            strength_schedule: null,
            trigger_mode: "both",
            role: old?.role ?? "unclassified",
          });
          delete row.costume_words;
          delete row.costumes;
        }
        if (!same || words.value !== wordsBaseline) {
          row.trigger_words = words.value;
          row.trigger_source = "manual";
        }
        if (keep?.value !== "keep")
          Object.assign(row, {
            linked: true,
            strength_model: 0.8,
            strength_clip: 0.8,
          });
        if (!old) next.rows.push(row);
        await apply(next, box.d);
      },
      true,
    );
    ok.disabled = true;
    box.finish();
    try {
      const res = await api.fetchApi("/models/loras");
      if (!res.ok) throw Error();
      for (const name of await res.json()) list.add(new Option(name, name));
      if (old) list.value = old.name;
      defaults();
      if (old) words.disabled = keep.disabled = false;
      if (!list.length) box.d.prepend(el("p", "", "注册目录没有 LoRA"));
      ok.disabled = !list.length;
    } catch {
      box.d.prepend(el("p", "", "无法读取注册目录"));
    }
  }
  function edit(i) {
    const { draft, apply } = session("detail").detail;
    const row = draft.rows[i];
    const box = popup(row.name);
    box.d.append(
      el("small", "lr-warning", row.sha256 || "未核对文件"),
      el(
        "div",
        "",
        valid(row.preferred_weight_hint)
          ? "建议权重 " + row.preferred_weight_hint
          : "默认权重 0.80",
      ),
    );
    const value = box.field("触发词", triggerText(row));
    const wordsBaseline = value.value;
    const mode = box.field(
      "出词方式 · 双零或停用时不出词",
      row.trigger_mode ?? "both",
      {
        both: "本体＋服装",
        core_only: "只要本体",
        costume_only: "仅衣词",
        manual: "手写 · 不自动加词",
      },
    );
    const role = box.field("用途", row.role ?? "unclassified", roles);
    if (row.locked) {
      value.disabled = mode.disabled = role.disabled = true;
    } else {
      box.action(
        "应用到节点",
        async () => {
          const next = clone(draft);
          const edited = next.rows[i];
          if (value.value !== wordsBaseline) {
            edited.trigger_words = value.value;
            edited.trigger_source = "manual";
          }
          edited.trigger_mode = mode.value;
          edited.role = role.value;
          await apply(next, box.d);
        },
        true,
      );
      // Keep file review independent of uncommitted edits in this dialog.
      const rebind = session("rebind", row.row_id).detail;
      box.action("复核文件", async () => {
        const sha = await hash(row.name, true);
        if (row.sha256 === sha) return;
        const next = clone(rebind.draft);
        next.rows[i].sha256 = sha;
        await rebind.apply(next, box.d);
      });
    }
    box.finish();
  }
  function menu(i, r) {
    const box = popup(short(r));
    const one = (label, fn) =>
      box.d.append(
        button(
          label,
          () => {
            box.d.close();
            fn();
          },
          "lr-line",
        ),
      );
    one(r.locked ? "解锁" : "锁定", () =>
      change((d) => (d.rows[i].locked = !r.locked), r.row_id),
    );
    if (!r.locked) {
      if (active(r))
        for (const solo of [true, false])
          one(
            solo
              ? read().rows.some((v) => v.locked && active(v))
                ? "与锁定项一起看"
                : "只看这一项"
              : "暂时排除",
            () => {
              temporary = { key: r.row_id, solo };
              render();
            },
          );
      one("触发词与用途", () => edit(i));
      one("恢复建议权重", () =>
        change(
          (d) =>
            (d.rows[i].strength_model = d.rows[i].strength_clip =
              valid(r.preferred_weight_hint) ? r.preferred_weight_hint : 0.8),
        ),
      );
      one("移除", () => change((d) => d.rows.splice(i, 1)));
    }
    box.finish();
  }
  function link(i, r) {
    const set = (v) => change((d) => Object.assign(d.rows[i], v));
    if (r.linked) return set({ linked: false });
    const both = (n) =>
      set({ linked: true, strength_model: n, strength_clip: n });
    if (r.strength_model === r.strength_clip) return both(r.strength_model);
    const box = popup("联动 M 与 C · 选择基准");
    box.action("以 M " + r.strength_model + " 为准", () =>
      both(r.strength_model),
    );
    box.action("以 C " + r.strength_clip + " 为准", () =>
      both(r.strength_clip),
    );
    box.finish();
  }
  function weight(i, r, side) {
    const k = "strength_" + side,
      input = el("input", "lr-weight");
    const connected = node.inputs.find((s) => s.name === side)?.link != null;
    if (!connected) input.classList.add("lr-off");
    input.title = side.toUpperCase() + (connected ? "" : " · 未接线，保留配置");
    input.disabled = r.locked;
    input.dataset.key = side + i;
    const number = r[k];
    input.value =
      Number(number.toFixed(2)) === number ? number.toFixed(2) : String(number);
    input.style.setProperty(
      "--fill",
      Math.min(100, Math.max(0, (number / 1.5) * 100)) + "%",
    );
    let initial = number;
    const update = (n, refocus = false) => {
      if (!valid(n)) {
        input.value = String(number);
        alert("M/C 须为 -100 到 100 的有限数值");
        return;
      }
      if (n === number) return;
      change(
        (d) => {
          d.rows[i][k] = n;
          if (r.linked) d.rows[i].strength_model = d.rows[i].strength_clip = n;
        },
        null,
        refocus ? { key: input.dataset.key, initial } : null,
      );
    };
    input.onfocus = () => input.select();
    input.onchange = () =>
      update(input.value.trim() ? Number(input.value) : NaN);
    input.onkeydown = (e) => {
      e.stopPropagation();
      if (e.key === "Enter") input.blur();
      if (e.key === "Escape") {
        input.value = String(number);
        input.blur();
      }
    };
    input.onwheel = (e) => {
      if (document.activeElement !== input || !e.deltaY) return;
      e.preventDefault();
      e.stopPropagation();
      update(
        Number(
          (
            Number(input.value) -
            Math.sign(e.deltaY) * (e.shiftKey ? 0.01 : 0.05)
          ).toFixed(12),
        ),
        true,
      );
    };
    input.ondblclick = () => update(initial, true);
    input.restore = (v) => {
      initial = v;
      input.focus({ preventScroll: true });
    };
    return input;
  }
  function picture(row) {
    const pic = button(
      "◇",
      () => library("detail", row.row_id),
      "lr-pic",
      "详情 · " + row.name,
    );
    const detail = { row: clone(row), images: [], costume: false };
    window.dispatchEvent(new CustomEvent("lorareader:previews", { detail }));
    const urls = detail.images.filter(
      (url) =>
        typeof url === "string" &&
        url.startsWith("/") &&
        !url.startsWith("//") &&
        !url.includes("\\"),
    );
    if (!urls.length) return pic;
    const thumb = el("img");
    thumb.src = urls[0];
    pic.replaceChildren(thumb);
    let timer,
      index = 0;
    const preview = el("div", "lr-preview", detail.costume ? "衣装" : "模型图");
    const image = el("img");
    preview.append(image);
    const arrows = (e) => {
      if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
        e.preventDefault();
        e.stopPropagation();
        index =
          (index + (e.key === "ArrowLeft" ? -1 : 1) + urls.length) %
          urls.length;
        image.src = urls[index];
      }
    };
    pic.onmouseenter = () => {
      timer = setTimeout(() => {
        if (!pic.isConnected) return;
        image.src = urls[0];
        const rect = pic.getBoundingClientRect();
        preview.style.left = Math.max(0, rect.left - 232) + "px";
        preview.style.top =
          Math.max(0, Math.min(innerHeight - 280, rect.top)) + "px";
        document.body.append(preview);
        window.addEventListener("keydown", arrows, true);
      }, 250);
    };
    pic.onmouseleave = () => {
      clearTimeout(timer);
      preview.remove();
      window.removeEventListener("keydown", arrows, true);
    };
    return pic;
  }
  function line(r, i) {
    const row = el(
      "div",
      "lr-row" + (!r.enabled || !included(r) ? " lr-muted" : ""),
    );
    const grip = el("span", "lr-drag", r.locked ? "◆" : "⠿");
    grip.draggable = !r.locked;
    grip.ondragstart = (e) => {
      drag = i;
      e.dataTransfer.setData("text/plain", r.row_id);
    };
    grip.ondragend = () => (drag = null);
    row.ondragover = (e) => {
      if (drag != null && !r.locked) e.preventDefault();
    };
    row.ondrop = (e) => {
      e.preventDefault();
      if (drag == null || r.locked) return;
      const from = drag;
      drag = null;
      change((d) => {
        const movable = d.rows.filter((a) => !a.locked);
        const pos = (idx) => movable.indexOf(d.rows[idx]);
        movable.splice(pos(i), 0, ...movable.splice(pos(from), 1));
        d.rows = d.rows.map((a) => (a.locked ? a : movable.shift()));
      });
    };
    const toggle = button(
      "",
      async () => {
        if (r.enabled) return change((d) => (d.rows[i].enabled = false));
        if (checking) return;
        checking = r.row_id;
        submitted = null;
        render();
        const { draft, apply } = session("enable").detail;
        draft.rows[i].enabled = true;
        try {
          await apply(draft);
        } catch (error) {
          if (error.name !== "AbortError") alert(error.message);
        } finally {
          checking = null;
          if (node.graph) render();
        }
      },
      "lr-toggle",
      r.enabled ? "停用" : "启用",
    );
    toggle.setAttribute("aria-pressed", r.enabled);
    const label = button(
      "",
      () => library("replace", r.row_id),
      "lr-name",
      "替换 · " + r.name,
    );
    label.append(
      el("span", "", short(r)),
      el("small", "lr-cut", roles[r.role] || "未分类"),
    );
    const nameCell = el("div", "lr-label");
    nameCell.append(label);
    if (r.costume?.name || r.costumes?.length) {
      label.lastChild.remove();
      const outfit = button(
        r.costume?.name || "本体",
        () => {
          if (!session("costume", r.row_id).open("atelier")) edit(i);
        },
        "lr-cut lr-flat",
      );
      outfit.disabled = r.locked;
      nameCell.append(outfit);
    }
    const chain = button(
      r.linked ? "↔" : "╱",
      () => link(i, r),
      "lr-link",
      r.linked ? "解除联动" : "联动",
    );
    label.disabled = chain.disabled = r.locked;
    toggle.disabled = r.locked || (!!checking && !r.enabled);
    row.append(
      grip,
      toggle,
      picture(r),
      nameCell,
      weight(i, r, "model"),
      chain,
      weight(i, r, "clip"),
      button("•••", () => menu(i, r), "", "更多"),
    );
    return row;
  }
  function recipe(action = "menu") {
    const { detail, open } = session("recipe");
    detail.action = action;
    if (open("recipe-menu")) return;
    const box = popup("完整配方 · 粘贴 JSON 导入或复制保存");
    const value = box.field(
      "仅在应用时替换节点",
      JSON.stringify(detail.draft, null, 2),
    );
    value.rows = 12;
    box.action(
      "应用到节点",
      () => detail.apply(JSON.parse(value.value), box.d),
      true,
    );
    box.finish();
  }
  function comparison() {
    if (session("ablation").open("compare")) return;
    const box = popup("临时对照 · 选择一项");
    read().rows.forEach((r, i) => {
      if (active(r) && !r.locked)
        box.d.append(
          button(
            short(r),
            () => {
              box.d.close();
              menu(i, r);
            },
            "lr-line",
          ),
        );
    });
    box.finish();
  }
  function render(focus) {
    root.querySelectorAll(".lr-pic").forEach((p) => p.onmouseleave?.());
    root.replaceChildren();
    let doc;
    try {
      doc = read();
      if (
        doc.schema_version !== 1 ||
        !["native", "naiba_visual"].includes(doc.engine) ||
        !Array.isArray(doc.rows) ||
        doc.rows.some(
          (r) =>
            !r ||
            typeof r.name !== "string" ||
            !valid(r.strength_model) ||
            !valid(r.strength_clip) ||
            (r.strength_schedule != null &&
              typeof r.strength_schedule.enabled !== "boolean"),
        )
      )
        throw Error();
    } catch {
      const original = el("textarea");
      original.readOnly = true;
      original.value = raw;
      root.append(
        el("div", "lr-warning", "版本、引擎或配置不受支持 · 只读"),
        original,
      );
      return;
    }
    const rows = doc.rows;
    const count = rows.filter((r) => r.enabled).length;
    node.title =
      "LoraReader Loader     " + count + " / " + rows.length + " 已启用";
    if (checking || submitted !== null) {
      const message = [
        checking ? "核对中，运行仍用已应用组合" : "",
        submitted !== null ? "上次提交使用 " + submitted : "",
      ]
        .filter(Boolean)
        .join(" · ");
      const notice = el("div", "lr-warning lr-cut", message);
      notice.title = message;
      root.append(notice);
    }
    if (temporary) {
      const bar = el("div", "lr-line lr-warning");
      const names =
        rows
          .filter((r) => included(r) && active(r))
          .map(short)
          .join("、") || "无";
      const list = el("span", "lr-grow lr-cut", "仅下次 · " + names);
      list.title = names;
      bar.append(
        list,
        button("恢复原组合", () => {
          temporary = null;
          render();
        }),
      );
      root.append(bar);
    }
    if (rows.length) {
      const head = el("div", "lr-head");
      head.append(
        button(
          (folded ? "▸ " : "▾ ") +
            (doc.name || "当前组合") +
            (folded && rows.length > 3 ? " +" + (rows.length - 3) : ""),
          () => {
            folded = !folded;
            render();
          },
          "lr-flat lr-grow lr-cut",
        ),
        el("small", "", "MODEL"),
        el("small", "", "CLIP"),
      );
      root.append(head, ...rows.slice(0, folded ? 3 : undefined).map(line));
    }
    const bottom = el("div", "lr-line");
    bottom.append(
      button("＋  添加 LoRA", () => library(), "lr-action lr-grow"),
      button(rows.length ? "配方 ▾" : "导入配方", () => recipe()),
      button("局部 / Naiba", () => recipe("partial")),
    );
    if (rows.length) bottom.append(button("对照测试", comparison));
    const status = el("div", "lr-line");
    const connected = node.inputs.some(
      (s) => ["model", "clip"].includes(s.name) && s.link != null,
    );
    const warning =
      connected === !!doc.words_only
        ? connected
          ? "只取词需断开 MODEL 和 CLIP"
          : "请接 MODEL 或 CLIP，或开启只取词"
        : "";
    status.append(
      button(
        (expanded ? "▾" : "▸") + " 提示词与其他端口",
        () => {
          expanded = !expanded;
          render();
        },
        "lr-flat lr-grow",
      ),
      el(
        "span",
        warning ? "lr-warning" : "lr-status",
        warning ||
          (doc.words_only
            ? "● 只取词"
            : rows.some((r) => r.enabled && r.strength_schedule?.enabled)
              ? "● Visual 曲线"
              : doc.engine === "naiba_visual"
                ? "● Visual"
                : "● 已应用"),
      ),
    );
    root.append(bottom, status);
    if (expanded) {
      root.append(
        button(
          (doc.words_only ? "☑" : "☐") + " 只取词（断开双路）",
          () => change((d) => (d.words_only = !d.words_only)),
          "lr-flat",
        ),
      );
      for (const [k, name] of [
        ["scene", "场景原文"],
        ["negative", "负向原文"],
      ]) {
        const t = el("textarea");
        t.placeholder = name;
        t.value = doc[k] ?? "";
        t.onchange = () => change((d) => (d[k] = t.value));
        t.onkeydown = (e) => e.stopPropagation();
        root.append(t);
      }
      root.append(
        el(
          "small",
          "",
          "外接词入队后确定 · trigger_words 仅含参与词，positive 已包含",
        ),
      );
    }
    layout();
    if (focus?.key)
      root
        .querySelector('[data-key="' + focus.key + '"]')
        ?.restore(focus.initial);
  }
  // Keep all slot descriptors and link indices intact. Only clip unused trailing sockets.
  function slotRows() {
    if (expanded) return 9;
    return Math.max(
      2,
      node.inputs.findLastIndex((s) => s.link != null) + 1,
      node.outputs.findLastIndex((s) => s.links?.length) + 1,
    );
  }
  const draw = node.drawSlots;
  if (draw)
    node.drawSlots = function (ctx, ...args) {
      ctx.save();
      ctx.beginPath();
      ctx.rect(
        -40,
        -40,
        this.size[0] + 80,
        40 + slotRows() * LiteGraph.NODE_SLOT_HEIGHT,
      );
      ctx.clip();
      try {
        return draw.call(this, ctx, ...args);
      } finally {
        ctx.restore();
      }
    };
  function layout() {
    height = Math.max(
      80,
      [...root.children].reduce((sum, item) => sum + item.offsetHeight + 7, 10),
    );
    node.widgets_start_y = slotRows() * LiteGraph.NODE_SLOT_HEIGHT + 4;
    node.setSize([
      Math.max(420, Math.min(560, node.size[0])),
      node.widgets_start_y + height + 5,
    ]);
    node.setDirtyCanvas(true, true);
  }
  const connected = node.onConnectionsChange;
  node.onConnectionsChange = function (...args) {
    connected?.apply(this, args);
    queueMicrotask(() => render());
  };
  const configured = node.onConfigure;
  node.onConfigure = function (...args) {
    configured?.apply(this, args);
    render();
  };
  const observer = new ResizeObserver(() => {
    if (root.isConnected) layout();
  });
  observer.observe(root);
  const removed = node.onRemoved;
  node.onRemoved = function (...args) {
    observer.disconnect();
    root.querySelectorAll(".lr-pic").forEach((p) => p.onmouseleave?.());
    removed?.apply(this, args);
  };
  render();
}
app.registerExtension({
  name: "LoraReader.Native",
  nodeCreated(node) {
    if (node.comfyClass === "LoraReaderLoader") install(node);
  },
});
