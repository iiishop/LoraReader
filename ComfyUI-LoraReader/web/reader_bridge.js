import { api } from "../../scripts/api.js";

let session = null;
let generation = 0;
function setSession(value) {
  generation++;
  session = value;
}
async function release(binding) {
  const res = await api.fetchApi("/lorareader/v1/reader/disconnect", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Library-Id": binding.library_id,
      "X-Reader-Session": binding.session,
    },
    body: "{}",
  });
  if (!res.ok) throw Error("本页已断开，服务端会话释放失败");
}
const labels = {
  matched: "可匹配",
  proposed: "手动指定 · 请核对摘要",
  reader_only: "仅 Reader",
  comfy_only: "仅 Comfy",
  shadowed: "被遮蔽",
  ambiguous: "有歧义",
  missing: "缺少模型",
  first: "首次绑定 · 无历史摘要",
  changed: "内容已变更",
  same_name: "仅文件名相同",
  relocated: "摘要相同 · 已移动",
  duplicate: "重复文件",
  verified: "摘要一致",
};
async function request(path, body, auth = null, image = false) {
  const headers = auth
    ? { "X-Library-Id": auth.library_id, "X-Reader-Session": auth.session }
    : {};
  const response = await api.fetchApi(
    "/lorareader/v1/" + path,
    body
      ? {
          method: "POST",
          headers: { ...headers, "Content-Type": "application/json" },
          body: JSON.stringify(body),
        }
      : { headers, cache: "no-store" },
  );
  const result = await (image && response.ok
    ? response.blob()
    : response.json());
  if (auth && auth !== session) throw Error("连接已变化");
  if (!response.ok) {
    if (auth && [409, 403, 503].includes(response.status)) setSession(null);
    throw Error(result.error || "读取失败");
  }
  return result;
}
function reader(action, params = {}, image = false) {
  if (!session) throw Error("请先绑定本机库");
  return request(
    "reader/" + action + "?" + new URLSearchParams(params),
    null,
    session,
    image,
  );
}
const extension = (window.LoraReaderComfy ??= {});
extension.reader = {
  get session() {
    return session && { ...session };
  },
  catalog: () => reader("catalog"),
  previews: (rel_path) => reader("previews", { rel_path }),
  image: (rel_path, file, image_id) =>
    reader(
      "image",
      { rel_path, file, image_id, library_id: session.library_id },
      true,
    ),
};
window.addEventListener(
  "lorareader:open-library",
  (e) => {
    if (session)
      e.detail.readerStatus = {
        connected: true,
        library_id: session.library_id,
      };
  },
  true,
);

function element(tag, parent, text = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  parent.append(node);
  return node;
}
// Only normalize trusted host names here. File imports use the strict wire format.
const wireName = (name) => name.replaceAll("\\", "/");
function menu({ draft, apply }) {
  draft = structuredClone(draft);
  for (const row of draft.rows) row.name = wireName(row.name);
  const dialog = element("dialog", document.body);
  dialog.className = "lr-bridge";
  dialog.setAttribute("aria-label", "配方与本机库");
  element(
    "style",
    dialog,
    `
 .lr-bridge{width:880px;max-height:82vh;background:#191c22;color:#edf0f6;border:1px solid #414856;border-radius:18px;padding:24px;font:14px/1.55 system-ui;box-shadow:0 24px 96px #0007}
 .lr-bridge::backdrop{background:#090d17a6}
 .lr-bridge header,.lr-bridge footer,.lr-bridge section,.lr-bridge article{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
 .lr-bridge h2{font-size:20px;margin:0 auto 0 0}
 .lr-bridge small{color:#adc0d6;font-size:13px;overflow-wrap:anywhere}
 .lr-bridge button,.lr-bridge select,.lr-bridge input{background:#303642;color:inherit;border:1px solid #454c59;padding:7px 12px;border-radius:8px;max-width:100%;font:inherit}
 .lr-bridge button{cursor:pointer}
 .lr-bridge button:hover{border-color:#91baff}
 .lr-bridge button.primary{background:#386de3;border-color:#5284ed;color:white}
 .lr-bridge button:disabled{opacity:.48;cursor:default}
 .lr-bridge main{background:#22262e;margin:16px 0;border-radius:12px;padding:14px;overflow:auto;max-height:43vh;min-height:140px}
 .lr-bridge article{padding:9px 0;border-bottom:1px solid #373c45;overflow-wrap:anywhere}
 .lr-bridge article span{flex:1;min-width:160px;white-space:pre-wrap}
 .lr-bridge img{width:56px;height:56px;object-fit:contain;border-radius:6px}
 .lr-bridge img:not([src]){visibility:hidden}
 .lr-bridge output{display:block;color:#ffcb83;margin-top:8px}
 .lr-bridge section{margin-top:14px}
 .lr-bridge footer{justify-content:flex-end}
 `,
  );
  const top = element("header", dialog);
  element("h2", top, "配方与本机库");
  element(
    "small",
    dialog,
    "完整 JSON 保留词层、曲线与独立 M/C，不含模型和图片。远程 GPU 请用文件交换。",
  );
  const bar = element("section", dialog);
  const panel = element("main", dialog);
  const message = element("output", dialog);
  const bottom = element("footer", dialog);
  let busy = false,
    previewId = 0,
    url;
  function button(parent, text, fn, primary = false) {
    const b = element("button", parent, text);
    if (primary) b.className = "primary";
    b.onclick = async () => {
      if (busy) return;
      busy = true;
      b.disabled = true;
      message.textContent = "正在核对…";
      try {
        await fn();
        if (message.textContent === "正在核对…") message.textContent = "";
      } catch (e) {
        message.textContent = e.message;
      } finally {
        busy = false;
        b.disabled = false;
      }
    };
    return b;
  }
  const close = () => dialog.close();
  button(top, "关闭", close);
  dialog.onclose = () => {
    previewId++;
    URL.revokeObjectURL(url);
    dialog.remove();
  };
  function reset() {
    previewId++;
    panel.replaceChildren();
    bottom.replaceChildren();
  }
  function save(snapshot) {
    const a = document.createElement("a");
    a.download = "LoraReader.json";
    a.href = URL.createObjectURL(
      new Blob([JSON.stringify(snapshot, null, 2)], {
        type: "application/json",
      }),
    );
    a.click();
    setTimeout(() => URL.revokeObjectURL(a.href), 1000);
  }
  async function review(snapshot, options = {}, source = null) {
    if (source && source !== session) throw Error("请重新连接当前库");
    const result = await request(
      "recipes/portable/import",
      {
        snapshot,
        ...options,
      },
      source,
    );
    reset();
    if (result.warning) {
      element("p", panel, result.warning);
      button(bottom, "导出原件", () => save(snapshot));
      return;
    }
    const next = result.snapshot;
    element(
      "b",
      panel,
      (next.name || "当前配方") +
        " · " +
        next.rows.length +
        " 项 · " +
        next.engine,
    );
    element(
      "p",
      panel,
      "正向　" +
        (next.preserve_original_prompt
          ? next.original_positive
          : next.scene || "—") +
        "　 /　负向　" +
        (next.negative || "—"),
    );
    if (!["native", "naiba_visual"].includes(next.engine))
      element("p", panel, "未知加载引擎，仅可导出");
    const choices = new Map();
    let confirmButton, hint;
    function syncChoices() {
      confirmButton.disabled = choices.size === 0;
      hint.textContent = choices.size
        ? "已选 " + choices.size + " 项"
        : "请先选择要重绑的文件";
    }
    for (const [i, item] of result.items.entries()) {
      const line = element("article", panel),
        row = next.rows[i];
      const name = element("span", line, row.name + "\n");
      element(
        "small",
        name,
        [
          labels[item.status],
          item.enabled ? "启用" : "已停用",
          "M " + row.strength_model,
          "C " + row.strength_clip,
          row.strength_schedule ? "含曲线" : "",
          row.sha256?.slice(0, 12),
        ]
          .filter(Boolean)
          .join(" · "),
      );
      if (item.status !== "verified") {
        const select = element("select", line);
        select.add(new Option("保持原绑定", ""));
        item.candidates.forEach((c, j) =>
          select.add(
            new Option(c.name + " · " + c.sha256.slice(0, 12), String(j)),
          ),
        );
        select.onchange = () => {
          if (select.value === "") choices.delete(item.row_id);
          else choices.set(item.row_id, item.candidates[Number(select.value)]);
          syncChoices();
        };
        button(line, "另选文件", () => {
          const picker = element("select", line);
          picker.add(new Option("选择注册文件…", ""));
          for (const name of result.registered)
            picker.add(new Option(name, name));
          button(line, "查验所选文件", () => {
            if (picker.value)
              return review(
                next,
                { propose: { [item.row_id]: picker.value } },
                source,
              );
          });
        });
        if (item.enabled)
          button(line, "停用此行", () => {
            row.enabled = false;
            return review(next, {}, source);
          });
      }
    }
    button(bottom, "强制复核", () => review(next, { force: true }, source));
    if (!result.ready)
      button(bottom, "按摘要查找全部注册文件", () =>
        review(next, { locate: true }, source),
      );
    button(bottom, "导出草稿", () => save(next));
    if (result.items.some((x) => x.status !== "verified")) {
      hint = element("small", bottom);
      confirmButton = button(
        bottom,
        "确认所选重绑",
        () => review(next, { choices: Object.fromEntries(choices) }, source),
        !result.ready,
      );
      syncChoices();
    }
    if (result.ready && ["native", "naiba_visual"].includes(next.engine))
      button(
        bottom,
        "替换节点配方",
        async () => {
          if (source) {
            if (source !== session) throw Error("请重新读取当前库");
            const verified = await request(
              "identity/verify",
              { snapshot: next },
              source,
            );
            if (!verified.ready) throw Error("文件已变化，请重新核对");
          }
          if (!dialog.open) return;
          const execution = structuredClone(next);
          execution.rows.forEach(
            (r, i) => (r.name = result.items[i].execution_name),
          );
          await apply(execution, dialog);
          close();
        },
        true,
      );
  }
  async function catalog() {
    reset();
    const bound = session;
    const { items } = await reader("catalog");
    const byPath = new Map(
      items.filter((i) => i.rel_path).map((i) => [i.rel_path, i]),
    );
    const controls = element("header", panel);
    const search = element("input", controls);
    search.placeholder = "筛选目录或文件名";
    const filter = element("select", controls);
    for (const [label, value] of [
      ["全部", ""],
      ["未匹配", "unmatched"],
      ["已选", "selected"],
      ["可匹配", "matched"],
    ])
      filter.add(new Option(label, value));
    const list = element("div", panel);
    const selected = new Set(draft.rows.map((r) => r.name));
    function render() {
      list.replaceChildren();
      previewId++;
      for (const item of items) {
        if (
          (filter.value === "selected" &&
            (!item.name || !selected.has(wireName(item.name)))) ||
          (filter.value === "matched" && item.status !== "matched") ||
          (filter.value === "unmatched" && item.status === "matched")
        )
          continue;
        if (
          !(item.rel_path || item.name)
            .toLowerCase()
            .includes(search.value.toLowerCase())
        )
          continue;
        const line = element("article", list);
        const title = element(
          "span",
          line,
          (item.rel_path || item.name) + "\n",
        );
        element(
          "small",
          title,
          [
            labels[item.status],
            item.rel_path && item.name,
            item.has_preview === false ? "暂无图片" : "",
          ]
            .filter(Boolean)
            .join(" · "),
        );
        if (item.has_preview) {
          const thumb = element("img", line);
          thumb.alt = "";
          let loaded = false;
          const preview = async () => {
            if (loaded || bound !== session) return;
            const id = ++previewId;
            const { items: pics } = await extension.reader.previews(
              item.rel_path,
            );
            if (id !== previewId || !pics.length) return;
            const blob = await extension.reader.image(
              item.rel_path,
              pics[0].filename,
              pics[0].image_id,
            );
            if (id !== previewId || !line.isConnected) return;
            URL.revokeObjectURL(url);
            url = URL.createObjectURL(blob);
            thumb.src = url;
            loaded = true;
          };
          line.onmouseenter = () =>
            preview().catch((e) => {
              message.textContent = e.message;
            });
          line.onmouseleave = () => previewId++;
          button(line, "预览", preview);
        }
        if (item.status === "matched")
          button(line, "加入草稿", () =>
            review(
              {
                ...draft,
                library_ref: bound.library_id,
                rows: [...draft.rows, member(item)],
              },
              {},
              bound,
            ),
          );
      }
    }
    function member(item, weight) {
      const preferred = Number(item.config?.preferred_weight);
      const w =
        weight ??
        (preferred >= 0.1 &&
        preferred <= 1.5 &&
        Number.isInteger(preferred * 20)
          ? preferred
          : 0.8);
      const words = item.config?.activation_text || [];
      return {
        row_id: crypto.randomUUID(),
        name: wireName(item.name),
        reader_rel_path: item.rel_path,
        enabled: true,
        locked: false,
        linked: true,
        strength_model: w,
        strength_clip: w,
        trigger_words: Array.isArray(words) ? words : [words],
        trigger_source: "reader",
        role: "other",
        trigger_mode: "both",
      };
    }
    search.oninput = filter.onchange = render;
    render();
    button(bottom, "读取 Reader 配方", async () => {
      const { recipes } = await reader("recipes");
      list.replaceChildren();
      controls.remove();
      element(
        "p",
        list,
        "按 Reader 基础字段读取，单权重同时用于 M/C。扩展曲线与衣装请用完整 JSON。",
      );
      if (!recipes.length) element("p", list, "当前库没有配方");
      for (const recipe of recipes)
        button(list, recipe.name, () => {
          const rows = recipe.loras.map((r) => {
            const item = byPath.get(r.rel_path);
            if (!item?.name)
              throw Error("请先在 Reader 核对缺件或遮蔽项 · " + r.rel_path);
            return member(
              item,
              r.weight == null ? undefined : Number(r.weight),
            );
          });
          const original = recipe.prompt_mode !== "separate";
          return review(
            {
              schema_version: 1,
              engine: "native",
              rows,
              name: recipe.name,
              source_recipe: { id: recipe.id, revision: recipe.revision },
              library_ref: bound.library_id,
              preserve_original_prompt: original,
              original_positive: original ? recipe.positive_prompt || "" : "",
              scene: original ? "" : recipe.positive_prompt || "",
              negative: recipe.negative_prompt || "",
            },
            {},
            bound,
          );
        });
    });
    button(bottom, "断开连接", async () => {
      if (bound !== session) throw Error("连接已变化");
      setSession(null);
      await release(bound);
      reset();
      element("p", panel, "已断开连接");
    });
  }
  async function connect() {
    reset();
    const attempt = ++generation;
    const info = await request("reader/status");
    if (!dialog.open || attempt !== generation) return;
    if (session && session.library_id !== info.library_id) setSession(null);
    element("h3", panel, info.library);
    element(
      "p",
      panel,
      Object.entries(info.counts)
        .map(([key, n]) => labels[key] + " " + n)
        .join("　"),
    );
    element(
      "small",
      panel,
      "仅连接运行 ComfyUI 的这台电脑。绑定只读，不更改 Reader 的选库。",
    );
    button(
      bottom,
      "确认绑定",
      async () => {
        const attempt = ++generation;
        const binding = await request("reader/bind", {
          library_id: info.library_id,
          confirm: true,
        });
        if (!dialog.open || attempt !== generation) {
          await release(binding);
          return;
        }
        const old = session;
        setSession(binding);
        if (old) await release(old);
        if (dialog.open && session === binding) await catalog();
      },
      true,
    );
  }
  button(bar, "检查同机 Reader", connect);
  if (session) button(bar, "浏览已绑定库", catalog);
  button(bar, "核对当前节点", () => review(draft));
  button(bar, "导出完整 JSON", async () =>
    save(await request("recipes/portable/export", { snapshot: draft })),
  );
  const input = element("input", bar);
  input.type = "file";
  input.hidden = true;
  input.accept = ".json";
  const legacy = element("label", bar);
  const box = element("input", legacy);
  box.type = "checkbox";
  legacy.append(" 旧路径");
  button(bar, "导入 JSON", () => input.click(), true);
  input.onchange = async () => {
    const file = input.files[0];
    input.value = "";
    if (!file || busy) return;
    busy = true;
    try {
      await review(JSON.parse(await file.text()), { legacy: box.checked });
    } catch (e) {
      message.textContent = e.message;
    } finally {
      busy = false;
    }
  };
  element("h3", panel, "当前节点 · " + draft.rows.length + " 项");
  element(
    "p",
    panel,
    "核对文件后可修复缺件或确认新版本。导入先预览，只有替换节点时才提交。",
  );
  element(
    "small",
    panel,
    "Reader 仅保存单权重。Naiba 数组不含衣装与场景。离线重开无需连接 Reader。",
  );
  dialog.showModal();
}
window.addEventListener("lorareader:open-recipe-menu", (event) => {
  if (
    event.defaultPrevented ||
    !["menu", "reader", "portable", undefined].includes(event.detail.action)
  )
    return;
  event.preventDefault();
  menu(event.detail);
});
