import { api } from "../../scripts/api.js";

const prefix = "lorareader.partial.v1.";
async function request(path, data) {
  const res = await api.fetchApi(
    "/lorareader/v1/" + path,
    data && {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(data),
    },
  );
  const result = await res.json();
  if (!res.ok) throw Error(result.error || "无法读取配方");
  return result;
}
function add(parent, tag, text = "", cls = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = cls;
  parent.append(node);
  return node;
}
function line(parent) {
  return add(parent, "div", "", "lr-line");
}
function summary(r) {
  return [
    r.enabled ? "开" : "关",
    r.name,
    "M " + r.strength_model,
    "C " + r.strength_clip,
    r.strength_schedule?.enabled
      ? "曲线 · " +
        (r.strength_schedule.strength_list?.trim() ||
          [
            r.strength_schedule.curve || "linear",
            r.strength_schedule.start_strength ?? r.strength_model,
            "→",
            r.strength_schedule.end_strength ??
              r.strength_schedule.start_strength ??
              r.strength_model,
          ].join(" "))
      : "",
    r.trigger_words,
    r.extra_triggers,
    { core_only: "仅核心词", costume_only: "仅衣装词", manual: "手写" }[
      r.trigger_mode
    ],
  ]
    .filter(Boolean)
    .join("  ");
}
function openRecipes({ draft, apply, graph }) {
  const { rows } = draft;
  const dialog = add(document.body, "dialog", "", "lr-dialog");
  dialog.style.cssText = "width:740px;max-height:84vh;overflow-wrap:anywhere";
  dialog.onclose = () => dialog.remove();
  const header = line(dialog);
  add(header, "h3", "局部配方与 Naiba", "lr-grow");
  const alert = add(dialog, "div", "", "lr-warning");
  const tabs = line(dialog);
  const body = add(dialog, "section");
  const status = add(dialog, "p", "正在核对 Visual…");
  let busy = false;
  function button(parent, label, fn, primary = false) {
    const b = add(parent, "button", label, primary ? "lr-action" : "");
    b.onclick = async () => {
      if (busy) return;
      busy = true;
      alert.textContent = "";
      body.inert = true;
      try {
        await fn();
      } catch (e) {
        alert.textContent = e.message;
        dialog.scrollTop = 0;
      } finally {
        body.inert = false;
        busy = false;
      }
    };
    return b;
  }
  add(header, "button", "关闭").onclick = () => dialog.close();
  function reset(title) {
    body.replaceChildren();
    add(body, "h3", title).style.marginTop = "20px";
    dialog.scrollTop = 0;
  }
  function choices(targets = false, selected = new Set()) {
    const checks = [];
    for (const row of rows) {
      const wrap = line(body);
      const label = add(wrap, "label", "", "lr-grow");
      label.style.cssText =
        "display:flex;align-items:center;gap:10px;margin:5px 0";
      const box = add(label, "input");
      box.type = "checkbox";
      box.style.width = "auto";
      box.disabled = row.role === "character" || (targets && !!row.locked);
      box.checked = !box.disabled && selected.has(row.row_id);
      add(
        label,
        "span",
        (row.locked ? "锁定 · " : "") +
          (row.role === "character" ? "角色 · " : "") +
          summary(row),
      );
      button(wrap, "复制路径", async () => {
        await navigator.clipboard.writeText(row.name);
        status.textContent = "已复制 " + row.name;
      });
      checks.push(() => (box.checked ? row.row_id : null));
    }
    return () => checks.map((read) => read()).filter(Boolean);
  }
  function library() {
    reset("另存选择");
    add(
      body,
      "p",
      "按当前顺序保留选中模型的权重、曲线、开关和触发词。仅存于此浏览器，角色与全局文本不随配方保存。",
    );
    const ids = choices();
    const tools = line(body);
    const name = add(tools, "input", "", "lr-grow");
    name.placeholder = "局部配方名称";
    button(
      tools,
      "另存选择",
      async () => {
        const title = name.value.trim();
        if (!title) throw Error("请填写名称");
        const items = await request("partial-recipes", { rows, ids: ids() });
        if (!dialog.open) return;
        localStorage.setItem(
          prefix + crypto.randomUUID(),
          JSON.stringify({ title, items }),
        );
        library();
      },
      true,
    );
    add(body, "h3", "已保存").style.marginTop = "22px";
    const keys = Object.keys(localStorage).filter((k) => k.startsWith(prefix));
    if (!keys.length) add(body, "p", "还没有局部配方。也可以从 Naiba 导入。");
    for (const key of keys) {
      const { title, items } = JSON.parse(localStorage.getItem(key));
      const wrap = line(body);
      add(wrap, "span", title + " · " + items.length + " 项", "lr-grow");
      button(wrap, "追加 / 替换", () => configure(title, items));
      button(wrap, "删除", () => {
        if (confirm("删除本机局部配方「" + title + "」？")) {
          localStorage.removeItem(key);
          library();
        }
      });
    }
  }
  function configure(title, items, previous) {
    reset(title + " · " + items.length + " 项");
    items.forEach((r) => add(body, "p", summary(r)));
    add(body, "h3", "选择被替换的行").style.marginTop = "20px";
    add(
      body,
      "p",
      "不勾选则追加。按行序逐一替换，多余项追加，未匹配的行保留。锁定行不变。",
    );
    const targets = choices(true, new Set(previous?.targets));
    const tools = line(body);
    const policy = add(tools, "select", "", "lr-grow");
    add(policy, "option", "重复文件 · 沿用现值（跳过）");
    add(policy, "option", "重复文件 · 采用预设");
    policy.selectedIndex = previous?.adopt ? 1 : 0;
    button(
      tools,
      "预览差异",
      async () => {
        const selection = {
          targets: targets(),
          adopt: policy.selectedIndex === 1,
        };
        const result = await request("partial-recipes/preview-apply", {
          rows,
          items,
          ...selection,
        });
        review({ ...draft, rows: result.rows }, result.changes, () =>
          configure(title, items, selection),
        );
      },
      true,
    );
  }
  function review(next, changes, back) {
    reset("应用前核对");
    changes.forEach((t) => add(body, "p", t));
    next.rows.forEach((r, i) => {
      const old = rows[i];
      if (JSON.stringify(old) === JSON.stringify(r)) return;
      const section = add(body, "div");
      section.style.cssText =
        "padding:10px;background:#343841;border-radius:8px;margin:8px 0";
      if (old) add(section, "div", "原 · " + summary(old));
      add(section, "div", "新 · " + summary(r)).style.color = "#9acaff";
      if (r.strength_schedule)
        add(section, "p", "完整曲线 · " + JSON.stringify(r.strength_schedule));
      if (r.sha256) add(section, "small", r.sha256);
      else add(section, "small", "无原始摘要 · 启用前需核对文件");
    });
    const tools = line(body);
    button(tools, "返回", back);
    if (JSON.stringify(draft) !== JSON.stringify(next))
      button(
        tools,
        "应用到节点",
        async () => {
          await apply(next, dialog);
          dialog.close();
        },
        true,
      );
    else add(tools, "span", "没有变化");
  }
  async function fromSource(source) {
    const stacks = await request("naiba/import", { source });
    if (stacks.length === 1) return configure("Naiba 副本", stacks[0]);
    reset("选择 Visual 副本");
    stacks.forEach((items, i) =>
      button(
        line(body),
        "#" + (i + 1) + " · " + items.map((r) => r.name).join(" / "),
        () => configure("Visual #" + (i + 1), items),
      ),
    );
  }
  function migration() {
    reset("从 Naiba 复制");
    add(
      body,
      "p",
      "请先将工作流另存副本。只读 Visual 当前配置或已转换的数组，保留原节点。Power 与 Testing 请先用原工具转换。",
    );
    for (const node of graph.findNodesByType("VisualLoRALoader")) {
      const widget = node.widgets?.find((w) => w.name === "lora_data");
      if (widget)
        button(line(body), "复制 Visual #" + node.id + " 当前配置", () =>
          fromSource(widget.value),
        );
    }
    const raw = add(body, "textarea");
    raw.placeholder = "粘贴 Naiba 数组或工作流 JSON";
    raw.rows = 6;
    const file = add(body, "input");
    file.type = "file";
    file.accept = ".json";
    button(
      line(body),
      "读取副本",
      async () =>
        fromSource(file.files[0] ? await file.files[0].text() : raw.value),
      true,
    );
    add(body, "h3", "加载引擎").style.marginTop = "22px";
    add(
      body,
      "p",
      "当前为 " +
        draft.engine +
        "。启用曲线时自动委托整组，非空手填表优先。List 仅可从原底模并联运行常量。",
    );
    const tools = line(body);
    for (const engine of ["native", "naiba_visual"])
      button(
        tools,
        engine === "native" ? "原生（曲线自动委托）" : "Naiba Visual",
        () =>
          review(
            { ...draft, engine },
            [draft.engine + " → " + engine],
            migration,
          ),
      );
  }
  function exchange() {
    reset("交付格式与损失");
    add(
      body,
      "p",
      "扩展完整配方 · 保留词层、选择和曲线。请在「配方」中导出，模型文件不随配方传输。",
    );
    add(
      body,
      "p",
      "Naiba 数组 · 保留顺序、禁用行、M/C、已知 SHA256 和曲线。丢弃触发词、衣装、场景、归属和锁定状态。",
    );
    add(
      body,
      "p",
      "Reader 原生 · 仅兼容已匹配的启用成员、单权重 M 与全局文本。独立 C、曲线和词层无法表达，超出编辑范围可能无法调整。此处不会写入 Reader。",
    );
    button(
      line(body),
      "导出 Naiba 数组",
      async () => {
        const result = await request("naiba/export", { rows });
        const url = URL.createObjectURL(
          new Blob([JSON.stringify(result, null, 2)], {
            type: "application/json",
          }),
        );
        const a = document.createElement("a");
        a.download = "naiba.json";
        a.href = url;
        a.click();
        setTimeout(() => URL.revokeObjectURL(url), 1000);
      },
      true,
    );
  }
  for (const [name, fn] of [
    ["局部配方", library],
    ["Naiba 导入与引擎", migration],
    ["导出", exchange],
  ]) {
    const tab = button(tabs, name, () => {
      for (const t of tabs.children) t.classList.toggle("lr-action", t === tab);
      fn();
    });
  }
  dialog.showModal();
  tabs.firstChild.click();
  request("naiba/capabilities")
    .then(
      (c) =>
        (status.textContent = c.visual
          ? "Visual 可用 · " + c.version.slice(0, 7)
          : c.reason),
    )
    .catch((e) => (status.textContent = e.message));
}
window.addEventListener("lorareader:open-recipe-menu", (event) => {
  if (event.detail.action !== "partial" || event.defaultPrevented) return;
  event.preventDefault();
  openRecipes(event.detail);
});
