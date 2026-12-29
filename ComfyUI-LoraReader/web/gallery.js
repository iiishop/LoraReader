import { api } from "../../scripts/api.js";
import {
  describe,
  matches,
  makeRow,
  replacementSession,
  removedBindings,
  hasManualWords,
  reorder,
  removeSelected,
} from "./lib/gallery-state.mjs";

const categories = ["角色", "画风", "细节", "概念", "光影", "其他", "未分类"];
const fields = {
  category: "分类",
  base: "基模",
  compat: "兼容性",
  dim: "Dim",
  alpha: "Alpha",
};
const storePrefix = "lorareader.gallery.v1";
let active = false;

function element(tag, cls = "", text = "") {
  const el = document.createElement(tag);
  el.className = cls;
  el.textContent = text;
  return el;
}
function button(label, action, cls = "", title = label) {
  const b = element("button", cls, label);
  b.title = title;
  b.setAttribute("aria-label", title);
  b.onclick = action;
  return b;
}
function select(label, options, value, change) {
  const el = element("select");
  el.setAttribute("aria-label", label);
  for (const option of options) el.add(new Option(option || label, option));
  el.value = value;
  el.onchange = () => change(el.value);
  return el;
}

function previews() {
  const cache = new Map(),
    jobs = new Map();
  let running = 0;
  function pump() {
    for (const [key, job] of jobs) {
      if (running >= 4) break;
      if (job.started) continue;
      job.started = true;
      running++;
      api
        .fetchApi(
          "/lorareader/v1/gallery/thumb?key=" + key.replace("/", "&index="),
          { signal: job.controller.signal, cache: "no-store" },
        )
        .then((res) => (res.ok ? res.blob() : null))
        .then((blob) => {
          if (!blob || !job.nodes.size) return;
          const url = URL.createObjectURL(blob);
          cache.set(key, url);
          if (cache.size > 48) {
            const first = cache.keys().next().value;
            URL.revokeObjectURL(cache.get(first));
            cache.delete(first);
          }
          for (const node of job.nodes) node.src = url;
        })
        .catch(() => {})
        .finally(() => {
          if (jobs.get(key) === job) jobs.delete(key);
          running--;
          pump();
        });
    }
  }
  function stop(node) {
    const key = node.dataset.key,
      job = jobs.get(key);
    if (job && job.nodes.delete(node) && !job.nodes.size) {
      jobs.delete(key);
      job.controller.abort();
    }
  }
  function load(node) {
    const key = node.dataset.key;
    if (cache.has(key)) {
      node.src = cache.get(key);
      return;
    }
    if (!jobs.has(key))
      jobs.set(key, { nodes: new Set(), controller: new AbortController() });
    jobs.get(key).nodes.add(node);
    pump();
  }
  const observer = new IntersectionObserver((entries) => {
    for (const e of entries)
      if (e.target.isConnected)
        e.isIntersecting ? load(e.target) : stop(e.target);
  });
  function picture(item, cls = "") {
    const frame = element(
      "div",
      "picture " + cls,
      item.missing ? "模型缺失" : "暂无预览",
    );
    if (!item.images) return frame;
    const img = element("img");
    img.alt = "";
    img.dataset.key = item.key + "/0";
    frame.append(img);
    observer.observe(img);
    if (item.images > 1) {
      let i = 0,
        timer;
      function show(index) {
        stop(img);
        i = (index + item.images) % item.images;
        img.dataset.key = item.key + "/" + i;
        img.removeAttribute("src");
        load(img);
      }
      frame.onmouseenter = () => {
        timer = setTimeout(() => show(i + 1), 250);
      };
      frame.onmouseleave = () => {
        clearTimeout(timer);
        if (i) show(0);
      };
      frame.onkeydown = (e) => {
        if (["ArrowLeft", "ArrowRight"].includes(e.key)) {
          e.preventDefault();
          show(i + (e.key === "ArrowRight" ? 1 : -1));
        }
      };
      frame.tabIndex = 0;
      frame.title = "悬停或按左右键切图";
      if (cls === "hero")
        frame.append(
          button("‹", () => show(i - 1), "prev", "上一张"),
          button("›", () => show(i + 1), "next", "下一张"),
        );
    }
    return frame;
  }
  function release(container) {
    for (const img of container.querySelectorAll("img")) {
      img.parentNode.onmouseleave?.();
      observer.unobserve(img);
      stop(img);
    }
  }
  return {
    picture,
    release,
    close() {
      observer.disconnect();
      for (const job of jobs.values()) {
        job.nodes.clear();
        job.controller.abort();
      }
      jobs.clear();
      for (const url of cache.values()) URL.revokeObjectURL(url);
    },
  };
}

function openLibrary({
  draft: source,
  apply,
  mode,
  rowId,
  node,
  readerStatus,
}) {
  const storeKey = storePrefix + "." + (api.user || "default");
  const draft = structuredClone(source);
  const root = element("div");
  document.body.append(root);
  const shadow = root.attachShadow({ mode: "open" });
  shadow.innerHTML = `<link rel="stylesheet" href="${new URL("./gallery.css", import.meta.url)}">
 <dialog aria-label="添加 LoRA">
 <header><strong>添加 LoRA</strong><button class="on">模型库</button><button>最近使用</button><span class="grow"></span><small>Reader 未连接</small><button aria-label="关闭">×</button></header>
 <main><nav></nav><section>
 <div class="tools"><input type="search" placeholder="搜索名称、目录、备注或触发词" aria-label="搜索"><button id="filters">筛选 ▾</button><span id="sort"></span><button id="view">列表</button></div>
 <div id="criteria" hidden></div>
 <div id="viewport"><div id="grid"></div></div>
 <div class="line"><label><input type="checkbox" checked id="recursive"> 包含子目录</label><input type="range" aria-label="预览大小" min="1" max="4" value="2"><span class="grow"></span><small id="range"></small><button id="back">‹</button><button id="forward">›</button></div>
 </section><aside></aside></main>
 <footer><b></b><span id="counts"></span><output role="status"></output><span class="grow"></span><button id="drawer">当前组合 ▴</button><button id="cancel">取消</button><button id="apply" class="primary">应用到节点</button></footer></dialog>`;
  const $ = (s) => shadow.querySelector(s),
    dialog = $("dialog"),
    nav = $("nav"),
    pane = $("aside"),
    viewport = $("#viewport"),
    grid = $("#grid");
  const images = previews(),
    request = new AbortController();
  const original =
    mode === "replace" ? draft.rows.find((r) => r.row_id === rowId) : null;
  const session = original && replacementSession(original);
  const target = session?.target;
  const state = { folder: null, recursive: true, query: "", filters: {} };
  const checked = new Set(),
    expanded = new Set(),
    branches = new Set();
  let directories = [];
  let models = [],
    byName = new Map(),
    results = [],
    focus,
    scope = mode === "recent" ? "最近使用" : "全部模型",
    sort = "名称排序",
    list = false,
    drawer = false,
    busy = false,
    ready = false;
  let columns = 4,
    height = 240,
    start = -1,
    drag,
    anchor,
    frame,
    returnFocus;
  const note = (text) => {
    $("output").textContent = text;
  };
  const index = () => draft.rows.findIndex((r) => r.row_id === rowId);
  const rowFor = (item) => draft.rows.find((r) => r.name === item.name);
  const modelFor = (row) =>
    byName.get(row.name) ?? describe({ name: row.name, missing: true });
  // Only revise a choice already made. A preview alone must never edit the draft.
  function updateChoice(item, toggle) {
    if (!session) return;
    const choice = session.derive(item, draft.rows, toggle);
    if (choice.selected) draft.rows[choice.position] = choice.candidate;
  }
  function syncTarget() {
    if (!target) return;
    const pos = index();
    const original = modelFor(target).title;
    const header = $("header strong");
    if (pos < 0) {
      header.textContent = "将移除 · " + original;
      note("应用后将移除「" + original + "」所在行，点「取消」放弃草稿");
      return;
    }
    header.textContent = "替换第 " + (pos + 1) + " 行 · " + original;
    const current = draft.rows[pos];
    note(
      "草稿第 " +
        (pos + 1) +
        " 行　" +
        original +
        (current.name === target.name ? "" : " → " + modelFor(current).title),
    );
  }
  function preview(item) {
    focus = item;
    drawer = false;
    for (const card of grid.querySelectorAll("article"))
      card.classList.toggle("focused", card.dataset.name === item.name);
    renderPane();
  }
  function read() {
    try {
      return new Map(JSON.parse(localStorage.getItem(storeKey) || "[]"));
    } catch {
      return new Map();
    }
  }
  function mark(item, data) {
    const map = read();
    map.set(item.key, { ...map.get(item.key), ...data });
    try {
      localStorage.setItem(storeKey, JSON.stringify([...map]));
    } catch {
      note("本地标记保存失败");
      return;
    }
    Object.assign(item, describe(item, data));
  }
  function close() {
    if (busy) return;
    request.abort();
    resize.disconnect();
    cancelAnimationFrame(frame);
    images.release(dialog);
    images.close();
    dialog.close();
    root.remove();
    active = false;
  }
  dialog.oncancel = (e) => {
    e.preventDefault();
    close();
  };
  function escape(e) {
    if (
      e.key === "Escape" &&
      !e.isComposing &&
      dialog.matches(":modal") &&
      !document.querySelector("dialog.lr-atelier[open]") &&
      !shadow.activeElement
    ) {
      e.preventDefault();
      e.stopPropagation();
      close();
    }
  }
  window.addEventListener("keydown", escape, {
    capture: true,
    signal: request.signal,
  });
  dialog.onkeydown = (e) => {
    e.stopPropagation();
    if (e.key === "Escape" && !e.isComposing) {
      e.preventDefault();
      close();
    }
  };
  dialog.onwheel = (e) => e.stopPropagation();
  $("#cancel").onclick = $("header button:last-child").onclick = close;
  $("header button").onclick = () => navigate("全部模型");
  $("header button:nth-of-type(2)").onclick = () => navigate("最近使用");
  function toggleDrawer() {
    drawer = !drawer;
    renderPane();
    if (!drawer && returnFocus?.isConnected)
      returnFocus.focus({ preventScroll: true });
  }
  $("#drawer").onclick = toggleDrawer;
  $("#apply").onclick = async () => {
    if (busy || !ready) return;
    const missing = draft.rows.find((r) => r.enabled && !byName.has(r.name));
    if (missing) {
      locate(missing);
      note("模型缺失，请先处理该行");
      return;
    }
    busy = true;
    dialog.inert = true;
    note("正在校验…");
    try {
      await apply(structuredClone(draft));
    } catch (error) {
      dialog.inert = false;
      busy = false;
      note(error?.message || "未应用，请检查节点后重试");
      return;
    }
    // Comfy can defer history sampling past an async bind. Flush the committed
    // graph before returning focus, so immediate Undo sees this transaction.
    const app = window.app;
    try {
      if (node?.graph && node.graph === app?.graph)
        app.extensionManager?.workflow?.activeWorkflow?.changeTracker?.checkState?.();
    } catch {
      // The node already accepted the draft. Never offer a duplicate submission.
      console.warn("LoraReader: host history update failed");
    }
    for (const row of draft.rows)
      if (byName.has(row.name)) mark(modelFor(row), { recent: Date.now() });
    busy = false;
    close();
  };
  function navigate(next, folder = null) {
    scope = next;
    state.folder = folder;
    refresh(true);
  }
  function sidebar() {
    nav.replaceChildren();
    const recent = scope === "最近使用";
    $("header button").classList.toggle("on", !recent);
    $("header button:nth-of-type(2)").classList.toggle("on", recent);
    for (const [name, count] of [
      ["全部模型", models.length],
      ["我的收藏", models.filter((m) => m.favorite).length],
      ["当前组合", draft.rows.length],
    ]) {
      const b = button(name, () => navigate(name), scope === name ? "on" : "");
      b.append(element("span", "", count));
      nav.append(b);
    }
    nav.append(element("small", "", "文件夹"));
    appendFolders();
  }
  function indexFolders() {
    const dirs = new Set();
    for (const { folder } of models) {
      let path = "";
      for (const part of folder.split("/").filter(Boolean)) {
        branches.add(path);
        path = path ? path + "/" + part : part;
        dirs.add(path);
      }
    }
    directories = ["", ...Array.from(dirs).sort()];
  }
  function appendFolders() {
    for (const dir of directories) {
      const parts = dir.split("/");
      if (parts.length > 1 && !expanded.has(parts.slice(0, -1).join("/")))
        continue;
      if (
        parts
          .slice(0, -1)
          .some((_, i) => !expanded.has(parts.slice(0, i + 1).join("/")))
      )
        continue;
      const line = element("div", "folder");
      line.style.paddingLeft = (parts.length - 1) * 14 + "px";
      if (dir && branches.has(dir))
        line.append(
          button(
            expanded.has(dir) ? "⌄" : "›",
            () => {
              expanded.has(dir) ? expanded.delete(dir) : expanded.add(dir);
              sidebar();
            },
            "toggle",
            "展开或收起 " + dir,
          ),
        );
      line.append(
        button(
          parts.at(-1) || "根目录",
          () => navigate("目录", dir),
          dir === state.folder ? "on" : "",
          dir || "根目录",
        ),
      );
      nav.append(line);
    }
  }
  function criteria() {
    const box = $("#criteria");
    box.replaceChildren();
    for (const [key, label] of Object.entries(fields)) {
      const options = new Set([
        "",
        "未知",
        ...(key === "category" ? categories : []),
        ...models.map((m) => m[key]).filter(Boolean),
      ]);
      box.append(
        select(label, options, state.filters[key] || "", (v) => {
          state.filters[key] = v;
          refresh(true);
        }),
      );
    }
    box.append(
      button("重置", () => {
        state.filters = {};
        criteria();
        refresh(true);
      }),
    );
  }
  $("#filters").onclick = () => {
    $("#criteria").hidden = !$("#criteria").hidden;
    criteria();
  };
  $("#sort").append(
    select("排序", ["名称排序", "最近使用", "目录排序"], sort, (v) => {
      sort = v;
      refresh(true);
    }),
  );
  $("#view").onclick = () => {
    list = !list;
    $("#view").textContent = list ? "网格" : "列表";
    layout(true);
  };
  $("#recursive").onchange = (e) => {
    state.recursive = e.target.checked;
    refresh(true);
  };
  $("input[type=range]").oninput = () => layout(true);
  $("input[type=search]").oninput = (e) => {
    if (!e.isComposing) {
      state.query = e.target.value;
      refresh(true);
    }
  };
  function refresh(reset = false) {
    if (!ready) return;
    invalidate();
    const pool = scope === "当前组合" ? draft.rows.map(modelFor) : models;
    results = pool.filter(
      (m) =>
        (scope !== "我的收藏" || m.favorite) &&
        (scope !== "最近使用" || m.recent) &&
        matches(m, state),
    );
    if (scope !== "当前组合") {
      if (sort === "最近使用" || scope === "最近使用")
        results.sort((a, b) => (b.recent || 0) - (a.recent || 0));
      else if (sort === "名称排序")
        results.sort((a, b) => a.title.localeCompare(b.title));
    }
    if (reset) {
      note("");
      viewport.scrollTop = 0;
      focus = results[0];
      drawer = false;
    }
    if (!drawer && !results.some((m) => m.name === focus?.name))
      focus = results[0];
    syncTarget();
    const enabled = draft.rows.filter((r) => r.enabled).length;
    $("footer b").textContent = "当前组合　" + draft.rows.length;
    $("#counts").textContent =
      enabled + " 项启用　·　" + (draft.rows.length - enabled) + " 项停用";
    $("#apply").disabled =
      !ready || JSON.stringify(source.rows) === JSON.stringify(draft.rows);
    $("#filters").classList.toggle(
      "on",
      Object.values(state.filters).some(Boolean),
    );
    const top = nav.scrollTop;
    sidebar();
    nav.scrollTop = top;
    layout(false);
    renderPane();
  }

  function layout(preserve) {
    if (preserve) invalidate();
    const first = Math.floor(viewport.scrollTop / height) * columns;
    const size = Number($("input[type=range]").value);
    columns = list
      ? 1
      : Math.max(
          1,
          Math.round((viewport.clientWidth + 17) / (110 + size * 40)),
        );
    height = list
      ? 50 + size * 10
      : Math.floor((viewport.clientWidth + 17) / columns) - 17 + 73;
    grid.style.height = Math.ceil(results.length / columns) * height + "px";
    if (preserve) viewport.scrollTop = Math.floor(first / columns) * height;
    start = -1;
    paint();
  }
  function paint() {
    const first = Math.floor(viewport.scrollTop / height);
    const end = Math.ceil(
      (viewport.scrollTop + viewport.clientHeight) / height,
    );
    $("#range").textContent = results.length
      ? first * columns +
        1 +
        " – " +
        Math.min(end * columns, results.length) +
        "　/　" +
        results.length
      : "0 项";
    if (start === first) return;
    start = first;
    const desired = new Set();
    for (
      let i = Math.max(0, first - 1);
      i <= end && i * columns < results.length;
      i++
    )
      desired.add(i);
    for (const row of Array.from(grid.children)) {
      if (row.dataset.line && desired.delete(Number(row.dataset.line)))
        continue;
      images.release(row);
      row.remove();
    }
    if (!results.length)
      grid.append(
        element(
          "p",
          "empty",
          ready ? "暂无符合条件的模型" : "正在读取注册清单…",
        ),
      );
    for (const i of desired) {
      const row = element("div", "cards" + (list ? " compact" : ""));
      row.dataset.line = i;
      row.style.cssText =
        "top:" +
        i * height +
        "px;height:" +
        height +
        "px;grid-template-columns:repeat(" +
        columns +
        ",minmax(0,1fr))";
      for (const item of results.slice(i * columns, i * columns + columns)) {
        const card = element("article");
        card.dataset.name = item.name;
        card.title = item.name;
        card.tabIndex = 0;
        card.classList.toggle("focused", item.name === focus?.name);
        card.onclick = () => preview(item);
        card.onkeydown = (e) => {
          if (e.target === card && e.key === "Enter") card.click();
        };
        const caption = element("div", "caption");
        caption.append(
          element("b", "", item.title),
          element(
            "small",
            "",
            item.missing
              ? "模型缺失"
              : (item.category || item.folder.split("/").at(-1) || "未分类") +
                  "　·　" +
                  (item.base || "未知"),
          ),
        );
        const chosen = rowFor(item);
        const add = button(
          chosen ? "✓" : target ? "替换" : "＋",
          (e) => {
            e.stopPropagation();
            choose(item);
          },
          chosen ? "check" : "add",
          chosen
            ? "定位 " + item.name
            : (target ? "替换为 " : "加入 ") + item.name,
        );
        add.disabled =
          !chosen &&
          (item.missing || target?.locked || (target && index() < 0));
        if (target && (index() < 0 || item.name === target.name) && !chosen)
          add.hidden = true;
        card.append(images.picture(item), caption, add);
        row.append(card);
      }
      grid.append(row);
    }
  }
  viewport.onscroll = () => {
    cancelAnimationFrame(frame);
    frame = requestAnimationFrame(paint);
  };
  $("#back").onclick = () => (viewport.scrollTop -= height);
  $("#forward").onclick = () => (viewport.scrollTop += height);
  const resize = new ResizeObserver(() => {
    if (ready) layout(true);
  });
  function invalidate() {
    images.release(grid);
    grid.replaceChildren();
  }
  function locate(row) {
    returnFocus = shadow.activeElement;
    drawer = true;
    anchor = row.row_id;
    renderPane();
    pane.querySelector(".located")?.scrollIntoView({ block: "nearest" });
  }
  function choose(item) {
    const existing = rowFor(item);
    if (existing) {
      locate(existing);
      note("已加入，已定位到对应行");
      return;
    }
    if (item.missing) return;
    focus = item;
    if (target) {
      if (target.locked || index() < 0) {
        note("目标行已锁定或移除");
        return;
      }
      const choice = session.derive(item, draft.rows);
      if (!choice.enabled) return;
      draft.rows[choice.position] = choice.candidate;
    } else {
      draft.rows.push(makeRow(item));
      note("已加入草稿");
    }
    drawer = false;
    refresh();
    const card = Array.from(grid.querySelectorAll("article")).find(
      (el) => el.dataset.name === item.name,
    );
    card?.focus({ preventScroll: true });
  }
  function renderPane() {
    images.release(pane);
    pane.replaceChildren();
    if (drawer) {
      renderRows();
      return;
    }
    pane.scrollTop = 0;
    const item = focus;
    if (!item) {
      pane.append(element("p", "empty", "选择模型查看详情"));
      return;
    }
    const existing = rowFor(item);
    const head = element("div", "line");
    head.append(element("strong", "grow", item.title));
    if (!item.missing)
      head.append(
        button(
          item.favorite ? "★" : "☆",
          () => {
            mark(item, { favorite: !item.favorite });
            refresh();
          },
          "star",
          "收藏或取消收藏",
        ),
      );
    const add = button(
      existing ? "✓ 已加入" : target ? "替换" : "＋ 加入",
      () => choose(item),
      "action",
    );
    add.disabled =
      !existing && (item.missing || target?.locked || (target && index() < 0));
    if (!target || (index() >= 0 && item.name !== target.name) || existing)
      head.append(add);
    pane.append(head);
    if (target && index() >= 0) {
      const diff = element("div", "diff");
      const { candidate, keep, enabled } = session.derive(item, draft.rows);
      const manual = hasManualWords(target);
      const weights = (r) => r.strength_model + " / " + r.strength_clip;
      diff.append(
        element(
          "b",
          "",
          target.locked ? "已锁定，无法替换" : "替换预览 · 手写文本保留",
        ),
        element(
          "div",
          "",
          "M / C　" + weights(target) + " → " + weights(candidate),
        ),
        element(
          "div",
          "",
          manual
            ? "手写词　" +
                (String(target.trigger_words || "") || "无") +
                "（保留）"
            : "自动词　− " +
                (String(target.trigger_words || "") || "无") +
                "　＋ " +
                (String(candidate.trigger_words || "") || "无"),
        ),
      );
      if (enabled) {
        for (const removal of removedBindings(target))
          diff.append(element("div", "", removal));
      }
      const label = element("label", "", "沿用原值");
      const check = element("input");
      check.type = "checkbox";
      check.checked = keep;
      check.disabled = !enabled;
      check.onchange = () => {
        updateChoice(item, check.checked);
        refresh();
      };
      label.prepend(check);
      diff.append(label);
      pane.append(diff);
    }
    pane.append(
      images.picture(item, "hero"),
      element("small", "path", item.name),
    );
    if (item.missing) return;
    if (item.shadowed)
      pane.append(
        element("p", "", "另有 " + item.shadowed + " 个同名文件被注册顺序遮蔽"),
      );
    const row = element("div", "line");
    row.append(
      element(
        "b",
        "grow",
        item.m != null ? "手动建议 M / C" : "默认权重 M / C",
      ),
      element("span", "chip", (item.m ?? 1) + "　/　" + (item.c ?? 1)),
    );
    pane.append(
      row,
      element("p", "", "触发词　" + (item.words || "无")),
      element(
        "small",
        "",
        Object.entries(fields)
          .map(([k, v]) => v + " " + (item[k] || "未知"))
          .join(" · "),
      ),
      element("p", "", "备注　" + (item.notes || "无")),
      element(
        "small",
        "",
        item.recent
          ? "上次应用　" + new Date(item.recent).toLocaleString()
          : "暂无使用记录",
      ),
    );
    pane.append(button("编辑本机标记", () => edit(item), "edit"));
    const mount = element("div", "layer-drop");
    pane.append(mount);
    window.dispatchEvent(
      new CustomEvent("lorareader:gallery-detail", {
        detail: {
          node,
          name: item.name,
          item,
          existing,
          openAtelier(source) {
            const base = JSON.stringify(draft);
            window.dispatchEvent(
              new CustomEvent("lorareader:open-atelier", {
                cancelable: true,
                detail: {
                  node,
                  rowId: existing?.row_id,
                  mode: "drawer",
                  source,
                  models,
                  readerStatus,
                  draft: structuredClone(draft),
                  apply: async (next) => {
                    if (!dialog.open || busy || JSON.stringify(draft) !== base)
                      throw Error("图库草稿已变化，请重新打开试衣间");
                    Object.assign(draft, structuredClone(next));
                    refresh();
                  },
                },
              }),
            );
          },
          container: mount,
          signal: request.signal,
        },
      }),
    );
  }
  function edit(item) {
    const form = element("form");
    for (const [key, label] of Object.entries({
      ...fields,
      words: "触发词",
      costumes: "服装名",
      notes: "备注",
      m: "建议 M",
      c: "建议 C",
    })) {
      const line = element("label", "line", label);
      const options = { category: categories, compat: ["兼容", "不兼容"] };
      const input = options[key]
        ? select("未知", ["", ...options[key]], item[key] || "", () => {})
        : element("input");
      input.name = key;
      if (key === "m" || key === "c") {
        input.type = "number";
        input.step = "any";
      }
      input.value = item[key] ?? "";
      input.maxLength = 500;
      line.append(input);
      form.append(line);
    }
    form.onsubmit = (e) => {
      e.preventDefault();
      const data = Object.fromEntries(new FormData(form));
      for (const key of ["m", "c"]) {
        data[key] = data[key] === "" ? null : Number(data[key]);
        if (data[key] !== null && !Number.isFinite(data[key])) {
          note("建议权重需要有效数字");
          return;
        }
      }
      const changed = ["m", "c", "words"].some(
        (key) => (item[key] ?? null) !== (data[key] === "" ? null : data[key]),
      );
      mark(item, data);
      if (changed) updateChoice(item);
      criteria();
      refresh();
    };
    form.append(element("button", "primary", "保存本机标记"));
    pane.append(form);
    pane.querySelector(".edit").remove();
    form.scrollIntoView({ block: "nearest" });
  }
  function renderRows() {
    const head = element("div", "line");
    head.append(
      element("strong", "grow", "当前组合 · " + draft.rows.length),
      button("返回详情", toggleDrawer),
    );
    pane.append(head);
    function move(from, to) {
      draft.rows = reorder(draft.rows, from, to);
      refresh();
    }
    draft.rows.forEach((row, i) => {
      const item = modelFor(row);
      const line = element(
        "div",
        "member" + (anchor === row.row_id ? " located" : ""),
      );
      line.title = row.name;
      const check = element("input");
      check.type = "checkbox";
      check.checked = checked.has(row.row_id);
      check.disabled = row.locked;
      check.setAttribute("aria-label", "选择第 " + (i + 1) + " 行");
      check.onchange = () =>
        check.checked ? checked.add(row.row_id) : checked.delete(row.row_id);
      const label = button(
        i + 1 + "　" + item.title,
        () => preview(item),
        "grow",
      );
      line.append(check, label);
      if (row.locked) line.append(element("small", "", "已锁定"));
      else {
        line.draggable = true;
        line.ondragstart = (e) => {
          drag = i;
          e.dataTransfer.setData("text/plain", String(i));
        };
        line.ondragend = () => {
          drag = null;
        };
        line.ondragover = (e) => e.preventDefault();
        line.ondrop = (e) => {
          e.preventDefault();
          if (drag != null) move(drag, i);
          drag = null;
        };
        for (const d of [-1, 1]) {
          let to = i + d;
          while (draft.rows[to]?.locked) to += d;
          const b = button(
            d < 0 ? "↑" : "↓",
            () => move(i, to),
            "",
            d < 0 ? "上移" : "下移",
          );
          b.disabled = !draft.rows[to];
          line.append(b);
        }
      }
      line.append(
        element(
          "small",
          "meta",
          (item.missing ? "缺件 · " : "") +
            (row.enabled ? "启用" : "停用") +
            "　M " +
            row.strength_model +
            "　C " +
            row.strength_clip,
        ),
      );
      pane.append(line);
    });
    pane.append(
      button(
        "移除所选",
        () => {
          draft.rows = removeSelected(draft.rows, checked);
          const retained = draft.rows.some((r) => checked.has(r.row_id));
          checked.clear();
          refresh();
          if (retained)
            note(
              "会改变锁定行位置，已保留相关行" +
                (target ? " · " + $("output").textContent : ""),
            );
          else if (!target) note("已移除所选");
        },
        "edit",
      ),
    );
    window.dispatchEvent(
      new CustomEvent("lorareader:gallery-selection", {
        detail: {
          container: pane,
          rows: structuredClone(draft.rows),
          checked: new Set(checked),
        },
      }),
    );
  }
  if (readerStatus?.connected) $("header small").textContent = "Reader 已连接";
  dialog.showModal();
  resize.observe(viewport);
  $("#apply").disabled = true;
  $("#drawer").disabled = true;
  grid.textContent = "正在读取注册清单…";
  async function load() {
    try {
      const response = await api.fetchApi("/lorareader/v1/gallery/models", {
        signal: request.signal,
        cache: "no-store",
      });
      if (!response.ok) throw Error();
      const data = await response.json();
      if (request.signal.aborted) return;
      const marks = read();
      models = data.map((item) => describe(item, marks.get(item.key)));
      indexFolders();
      byName = new Map(models.map((item) => [item.name, item]));
      if (mode === "replace" && !target) {
        note("找不到替换目标，请重新打开");
        return;
      }
      ready = true;
      $("#drawer").disabled = false;

      const initial = draft.rows[index()];
      focus = initial ? modelFor(initial) : undefined;
      refresh();
      if (initial && !byName.has(initial.name)) {
        focus = modelFor(initial);
        renderPane();
      }
      $("input[type=search]").focus();
    } catch {
      if (!request.signal.aborted)
        grid.replaceChildren(button("清单读取失败，重试", load));
    }
  }
  load();
}

if (typeof window !== "undefined")
  window.addEventListener("lorareader:open-library", (e) => {
    if (e.defaultPrevented) return;
    if (e.detail.mode === "recipes") {
      const recipe = new CustomEvent("lorareader:open-recipe-menu", {
        cancelable: true,
        detail: { ...e.detail, action: "open" },
      });
      if (!window.dispatchEvent(recipe)) e.preventDefault();
      return;
    }
    e.preventDefault();
    if (active) return;
    active = true;
    openLibrary(e.detail);
  });
