import { app } from "../../scripts/app.js";
import { api } from "../../scripts/api.js";
import { borrow, layerLabels, layerValue } from "./lib/proof.mjs";

const prefix = "/lorareader/v1/proof/";
const privacy = "分享前请检查标准工作流，可能含私人信息。";
const label = {
  recoverable_workflow: "可恢复工作流",
  restorable_combo: "可还原组合",
  reference_only: "仅参考图",
};
const sessions = new WeakMap();
function el(tag, text = "", cls = "") {
  const e = document.createElement(tag);
  e.textContent = text;
  e.className = cls;
  return e;
}
function button(text, fn, cls = "") {
  const b = el("button", text, cls);
  b.type = "button";
  b.onclick = async () => {
    const modal = b.closest("dialog.lr-proof");
    b.disabled = true;
    try {
      await fn();
    } catch (error) {
      if (!modal || modal.open) alert(error.message);
    } finally {
      b.disabled = false;
    }
  };
  return b;
}
async function request(route, params = {}, post = false) {
  const png = params instanceof File;
  const res = await api.fetchApi(
    route === "bind"
      ? "/lorareader/v1/bind"
      : prefix + route + (post ? "" : "?" + new URLSearchParams(params)),
    post
      ? {
          method: "POST",
          headers: { "Content-Type": png ? "image/png" : "application/json" },
          body: png ? params : JSON.stringify(params),
        }
      : {},
  );
  if (!res.ok)
    throw Error(
      (await res.json().catch(() => null))?.error ??
        "读取失败，请核对本机连接和图片格式",
    );
  return res.json();
}
const post = (route, data) => request(route, data, true);
const short = (name) => name.replace(/\.safetensors$/i, "");
const weight = (r) => "M " + r.effective_m + "　C " + r.effective_c;
// Register before the gallery installs its window capture listener. Disabling a
// button or rebuilding the list can move focus to BODY. Leave the native close
// request to the browser, which knows the topmost modal even without focus.
window.addEventListener(
  "keydown",
  (event) => {
    if (event.key !== "Escape" || event.isComposing) return;
    if (document.querySelector("dialog.lr-proof:modal"))
      event.stopImmediatePropagation();
  },
  true,
);
function panel(title, sub, opener) {
  const d = el("dialog", "", "lr-proof");
  const head = el("header");
  head.append(
    el("strong", title),
    button("关闭", () => d.close()),
  );
  d.append(head, el("p", sub));
  d.onclose = () => {
    d.remove();
    if (opener?.isConnected) opener.focus({ preventScroll: true });
  };
  d.onwheel = (e) => e.stopPropagation();
  document.body.append(d);
  d.showModal();
  return d;
}
const style = el(
  "style",
  `
.lr-proof{box-sizing:border-box;margin:auto;width:826px;max-height:80vh;overflow:auto;color:#253448;background:#f6f8fb;border:1px solid #ccd6e1;border-radius:16px;padding:22px;font:14px/1.55 system-ui;box-shadow:0 16px 60px #13254140;color-scheme:light}
.lr-proof::backdrop{background:#12223b70}
.lr-proof header,.lr-proof section{display:flex;align-items:center;gap:10px;flex-wrap:wrap}
.lr-proof header{justify-content:space-between;font-size:20px}
.lr-proof p{margin:10px 0;color:#50647e;overflow-wrap:anywhere;white-space:pre-wrap}
.lr-proof article{margin-top:14px;border:1px solid #d7e1ec;padding:16px;border-radius:12px;background:white;display:flex;gap:18px;align-items:start}
.lr-proof article>div{flex:1;min-width:0}
.lr-proof img{width:176px;max-height:236px;object-fit:contain;border-radius:9px;background:#e9eef4;image-rendering:auto}
.lr-proof button,.lr-proof select{font:inherit;border:1px solid #cedae8;background:white;color:#244465;padding:6px 11px;border-radius:8px;cursor:pointer;margin:3px 6px 3px 0}
.lr-proof button:hover{border-color:#367bd6;color:#1259bb}
.lr-proof .primary{background:#1865ca;color:white}
.lr-proof .primary:hover{background:#1354a8;color:white}
.lr-proof button:disabled{opacity:.6}
.lr-proof pre{white-space:pre-wrap;overflow-wrap:anywhere;max-height:220px;overflow:auto;font-size:13px}
.lr-proof summary{cursor:pointer;color:#205897;padding:8px 0}
.lr-proof details{border-bottom:1px solid #dee5ee}
.lr-proof strong{font-weight:650}
`,
);
document.head.append(style);
function details(title, value) {
  const fold = el("details");
  fold.append(
    el("summary", title),
    el(
      "pre",
      typeof value === "string" ? value : JSON.stringify(value, null, 2),
    ),
  );
  return fold;
}
function remember(record, row, dialog) {
  return button("在这个底模上记住", async () => {
    await post("weight-memory", {
      proof_id: record.proof_id,
      lora_sha256: row.sha256,
    });
    if (dialog.open) alert("已记住 " + short(row.name) + " · " + weight(row));
  });
}
function showResults(message) {
  const d = panel(
    "LR Proof · 本次成片",
    message.proofs[0].metadata
      ? privacy
      : "元数据已禁用 · 本次仅可临时收藏，无参图无法恢复",
  );
  message.proofs.forEach((card, index) => {
    const article = el("article"),
      img = el("img"),
      body = el("div");
    img.src = api.apiURL("/view?" + new URLSearchParams(message.images[index]));
    body.append(
      el(
        "strong",
        "第 " +
          (index + 1) +
          " 张　" +
          (card.scope === "verified" ? "已核对支路" : "局部记录"),
      ),
    );
    article.append(img, body);
    d.append(article);
    const collect = button(
      "加入收藏",
      async () => {
        const { record } = await post("result", {
          proof_handle: card.proof_handle,
        });
        const event = new CustomEvent("lorareader:open-collect", {
          cancelable: true,
          detail: {
            proofHandle: card.proof_handle,
            takeRecord: structuredClone(record),
            mode: "new-recipe",
          },
        });
        if (window.dispatchEvent(event))
          throw Error("收藏模块未加载，未写入 Reader");
      },
      "primary",
    );
    if (!card.metadata) {
      body.append(collect);
      return;
    }
    if (card.warning) body.append(el("p", card.warning));
    post("result", { proof_handle: card.proof_handle })
      .then(({ record }) => {
        body.append(
          el(
            "p",
            [
              record.ckpt_name ?? "底模未知",
              record.sampling?.seed != null
                ? "种子 " + record.sampling.seed
                : "采样未知",
            ].join("　·　"),
          ),
        );
        for (const row of record.applied_rows) {
          body.append(el("p", short(row.name) + "　" + weight(row)));
          if (card.archived && record.ckpt_sha256 && !row.schedule_active)
            body.append(remember(record, row, d));
        }
        body.append(details("查看执行记录", record), collect);
      })
      .catch((e) => body.append(el("p", e.message)));
  });
}
app.registerExtension({
  name: "LoraReader.Proof",
  nodeCreated(node) {
    if (node.comfyClass !== "LRProof") return;
    let latest;
    const widget = node.addWidget(
      "button",
      "留片 · 运行后查看结果",
      null,
      () => (latest ? showResults(latest) : alert("请先运行 LR Proof")),
      { serialize: false },
    );
    const original = node.onExecuted;
    node.onExecuted = function (message) {
      original?.call(this, message);
      if (message?.proofs?.length) {
        latest = message;
        widget.name =
          "查看留片 · " + message.proofs.length + " 张　/　加入收藏";
        node.setDirtyCanvas(true, true);
      }
    };
  },
});
async function base(node) {
  const checkpoint = node.getInputNode?.(node.findInputSlot("model"));
  if (
    checkpoint?.type !== "CheckpointLoaderSimple" ||
    checkpoint !== node.getInputNode(node.findInputSlot("clip"))
  )
    return {};
  const name = checkpoint.widgets.find((w) => w.name === "ckpt_name")?.value;
  if (!name) return {};
  return { name, ...(await request("checkpoint", { name })) };
}
async function identity(name) {
  return (await post("bind", { name, force: true })).sha256;
}
async function recommendations() {
  const reader = window.LoraReaderComfy?.reader;
  if (!reader?.session) return new Map();
  const { items, library_id } = await reader.catalog();
  if (reader.session?.library_id !== library_id) return new Map();
  const hints = new Map();
  for (const item of items) {
    const w = Number(item.config?.preferred_weight);
    if (
      item.status === "matched" &&
      w >= 0.1 &&
      w <= 1.5 &&
      Number.isInteger(w * 20)
    )
      hints.set(item.name.replaceAll("\\", "/"), w);
  }
  return hints;
}
function memories(sha, ckpt, engine) {
  return request("weight-memory", {
    lora_sha256: sha,
    engine,
    ...(ckpt ? { ckpt_sha256: ckpt } : {}),
  });
}
window.addEventListener(
  "lorareader:open-library",
  (e) => {
    const session = e.detail;
    if (session.mode === "recipes") return;
    sessions.set(session.node, { ...session });
    const apply = session.apply;
    session.apply = async (draft) => {
      const added = draft.rows.filter(
        (r) =>
          !session.draft.rows.some(
            (old) => old.row_id === r.row_id || old.name === r.name,
          ),
      );
      if (added.length) {
        const ckpt = await base(session.node);
        if (ckpt.ckpt_sha256) {
          const hints = await recommendations().catch(() => new Map());
          for (const r of added) {
            const sha = await identity(r.name);
            const saved = (await memories(sha, ckpt.ckpt_sha256, draft.engine))
              .items[0];
            const recommended = hints.get(r.name.replaceAll("\\", "/"));
            if (
              saved &&
              confirm(
                short(r.name) +
                  " · " +
                  short(ckpt.name) +
                  "\n采用个人值 M " +
                  saved.m +
                  " / C " +
                  saved.c +
                  (recommended != null
                    ? "？\n取消后可选 Reader 建议 " + recommended + " · 当前 M "
                    : "？\n取消保留图库建议 M ") +
                  r.strength_model +
                  " / C " +
                  r.strength_clip,
              )
            ) {
              Object.assign(r, {
                strength_model: saved.m,
                strength_clip: saved.c,
                linked: saved.m === saved.c,
                sha256: sha,
              });
            } else if (
              recommended != null &&
              confirm(
                short(r.name) +
                  " · 使用 Reader 推荐 M / C " +
                  recommended +
                  "？取消保留当前建议",
              )
            ) {
              Object.assign(r, {
                strength_model: recommended,
                strength_clip: recommended,
                linked: true,
                sha256: sha,
              });
            }
          }
          if ((await base(session.node)).ckpt_sha256 !== ckpt.ckpt_sha256)
            throw Error("底模已变化，请重新确认");
        }
      }
      await apply(draft);
    };
  },
  { capture: true },
);
async function restore(context, record, key, modal) {
  const { session, container } = context;
  if (!container.isConnected) throw Error("模型库已关闭，请重新打开");
  const { draft, skipped } = borrow(session.draft, record.snapshot, key);
  const describe = (r) =>
    short(r.name) +
    " " +
    r.strength_model +
    "/" +
    r.strength_clip +
    (r.enabled ? "" : " (停用)");
  const msg = [
    "将直接应用到节点并关闭模型库，未提交的图库编辑将丢弃。",
    "应用内容 · " + (layerLabels[key] ?? "整套组合"),
    draft.rows.map(describe).join("、"),
    "场景 · " + (draft.scene ?? ""),
    "负向 · " + (draft.negative ?? ""),
    skipped.length ? "跳过锁定或不匹配项 · " + skipped.join("、") : "",
  ].join("\n");
  if (!confirm(msg)) return;
  for (const r of draft.rows) {
    if (
      !r.sha256 &&
      !session.draft.rows.some(
        (old) => JSON.stringify(old) === JSON.stringify(r),
      )
    ) {
      const sha = await identity(r.name);
      if (!confirm("原文件身份未知，确认首次绑定？\n" + r.name + "\n" + sha))
        return;
      if ((await identity(r.name)) !== sha) throw Error("确认后文件已变化");
      r.sha256 = sha;
    }
  }
  await session.apply(draft, modal);
  modal.close();
  container.getRootNode().querySelector("#cancel")?.click();
}
function inspect(file, context, { record, level, unknown, workflow, layered }) {
  const d = panel(
    "从图里只借一层　·　" + label[level],
    privacy +
      "\n" +
      (unknown.length
        ? "未知 / 待核对　" + unknown.join("、")
        : "请核对本机模型、底模与节点版本"),
    context.drop,
  );
  const img = el("img");
  img.src = URL.createObjectURL(file);
  d.addEventListener("close", () => URL.revokeObjectURL(img.src));
  const preview = el("article"),
    body = el("div");
  preview.append(img, body);
  d.append(preview);
  body.append(
    el("strong", file.name),
    el("p", "当前关联候选 · " + context.name),
  );
  if (!record) {
    body.append(el("p", "仅供目视核对，不写入使用历史或生成设置。"));
    return;
  }
  body.append(
    el(
      "p",
      record.snapshot.rows
        .map(
          (r) =>
            short(r.name) +
            (r.enabled ? "" : "（停用）") +
            " " +
            r.strength_model +
            "/" +
            r.strength_clip,
        )
        .join("　·　"),
    ),
  );
  if (workflow)
    body.append(
      button(
        "载入副本",
        async () => {
          if (
            !confirm(
              "外来工作流请先核对来源，保存当前工作后继续。不会自动执行或收藏。",
            )
          )
            return;
          workflow.id = crypto.randomUUID();
          await app.loadGraphData(
            workflow,
            true,
            true,
            "Proof-" + workflow.id.slice(0, 8) + ".json",
          );
          d.close();
          context.container.getRootNode().querySelector("#cancel")?.click();
        },
        "primary",
      ),
    );
  body.append(button("恢复组合", () => restore(context, record, "all", d)));
  if (!layered) {
    body.append(el("p", "扁平参数，仅可核对已知成员和权重。"));
    return;
  }
  for (const [key, title] of Object.entries(layerLabels)) {
    const value = layerValue(record, key);
    const present = Array.isArray(value) ? value.length > 0 : value != null;
    const fold = details(
      title +
        (present
          ? "　·　" + (Array.isArray(value) ? value.length + " 项" : "预览")
          : "　·　未知"),
      Array.isArray(value)
        ? value
            .map((r) =>
              r.strength_model != null
                ? short(r.name) +
                  "　M " +
                  r.strength_model +
                  " / C " +
                  r.strength_clip +
                  (r.enabled ? "" : " · 停用") +
                  "　" +
                  (r.trigger_words ?? "")
                : JSON.stringify(r),
            )
            .join("\n")
        : value,
    );
    if (present && key !== "sampling")
      fold.append(
        button("只取" + title, () => restore(context, record, key, d)),
      );
    if (present && key === "sampling")
      fold.append(el("p", "生成设置属于采样器，可核对后从工作流副本使用。"));
    d.append(fold);
  }
}
function history(context, sha) {
  const d = panel(
    "我用它画过　·　" + short(context.name),
    "仅显示已核对支路的本机留片。星标只保存在本机。" + privacy,
    context.show,
  );
  const tools = el("section"),
    list = el("div"),
    select = el("select");
  const toggle = el("input"),
    enabled = el("input");
  const favoriteLabel = el("label", " 只看收藏"),
    onLabel = el("label", " 记录历史");
  enabled.type = toggle.type = "checkbox";
  favoriteLabel.prepend(toggle);
  onLabel.prepend(enabled);
  select.add(new Option("全部搭档", ""));
  tools.append(select, favoriteLabel, onLabel);
  d.append(tools, list);
  let seq = 0;
  async function load(offset = 0) {
    if (!d.open) return;
    const version = ++seq;
    const data = await request("history", {
      lora_sha256: sha,
      partner: select.value,
      favorites: toggle.checked ? "1" : "0",
      offset,
    });
    if (version !== seq || !d.open) return;
    enabled.checked = data.enabled;
    list.replaceChildren();
    if (!data.items.length)
      list.append(el("p", "暂无匹配成片，可在模型详情手动导入 PNG。"));
    for (const item of data.items) {
      const proof_id = item.proof_id;
      const row = item.applied_rows.find((r) => r.sha256 === sha);
      const partners = item.applied_rows.filter((r) => r.sha256 !== sha);
      for (const p of partners)
        if (![...select.options].some((o) => o.value === p.sha256))
          select.add(
            new Option(short(p.name) + " · " + p.sha256.slice(0, 8), p.sha256),
          );
      const article = el("article"),
        img = el("img"),
        body = el("div");
      img.alt =
        short(row.name ?? context.name) +
        " · " +
        (item.ckpt_name ?? "底模未知") +
        " 成片";
      img.onerror = () => {
        img.alt = "缩略图不可用，请核对原图或重绑";
      };
      img.loading = "lazy";
      img.src = api.apiURL(
        prefix + "thumbnail?" + new URLSearchParams({ proof_id }),
      );
      article.append(img, body);
      body.append(
        el("strong", (item.ckpt_name ?? "底模未知") + "　·　" + weight(row)),
        el(
          "p",
          new Date(item.saved_at).toLocaleString() +
            "　·　" +
            (partners.map((r) => short(r.name)).join("、") || "单独使用"),
        ),
        button(item.favorite ? "★ 已收藏" : "☆ 本机收藏", async () => {
          await post("history", { proof_id, favorite: !item.favorite });
          await load();
        }),
        button("重绑原图", async () => {
          const path = prompt(
            "输入输出目录内的新相对路径，将核对完整图片摘要",
            item.path,
          );
          if (path) {
            await post("history", { proof_id, path });
            await load(offset);
          }
        }),
      );
      if (item.ckpt_sha256 && !row.schedule_active)
        body.append(remember(item, row, d));
      if (item.snapshot.rows.some((r) => r.role === "style"))
        body.append(
          button("只恢复画风", () => restore(context, item, "style", d)),
        );
      body.append(
        button("整套恢复", () => restore(context, item, "all", d), "primary"),
        details("执行记录与配方快照", item),
      );
      list.append(article);
    }
    if (offset) list.append(button("上一页", () => load(offset - 50)));
    if (data.items.length === 50)
      list.append(button("下一页", () => load(offset + 50)));
  }
  function refresh() {
    load().catch((e) => {
      if (d.open) alert(e.message);
    });
  }
  select.onchange = toggle.onchange = refresh;
  enabled.onchange = async () => {
    enabled.disabled = true;
    try {
      await post("history", { enabled: enabled.checked });
    } catch (e) {
      enabled.checked = !enabled.checked;
      if (d.open) alert(e.message);
    } finally {
      enabled.disabled = false;
    }
  };
  // Release the opener immediately so it can regain focus during a slow read.
  refresh();
}
window.addEventListener("lorareader:gallery-detail", ({ detail }) => {
  const { container, node, name } = detail,
    session = sessions.get(node);
  if (!session) return;
  const drop = button("＋　从图里只借一层 · 拖入 PNG", () => input.click());
  drop.style.cssText =
    "display:block;width:100%;border:1px dashed #83a9d7;background:#eff6ff;color:#215b9d;padding:12px 4px;border-radius:9px;margin:10px 0";
  const input = el("input");
  input.type = "file";
  input.accept = "image/png";
  input.hidden = true;
  let selection = 0;
  async function open(file) {
    if (!file) return;
    const revision = ++selection;
    const current = () =>
      revision === selection &&
      container.isConnected &&
      !detail.signal?.aborted;
    try {
      const parsed = await post("inspect-png", file);
      if (current()) inspect(file, context, parsed);
    } catch (error) {
      if (current()) alert(error.message);
    }
  }
  input.onchange = () => {
    open(input.files[0]);
    input.value = "";
  };
  drop.ondragover = drop.ondrop = (e) => {
    e.preventDefault();
    e.stopPropagation();
    if (e.type === "drop") open(e.dataTransfer.files[0]);
  };
  const hint = el("p");
  const show = button(
    "我用它画过　›",
    async () => {
      const revision = ++selection;
      const sha = await identity(name);
      if (revision === selection && container.isConnected)
        history(context, sha);
    },
    "action",
  );
  const context = { ...detail, session, drop, show };
  container.append(hint, show, drop, input);
  async function suggest() {
    const ckpt = await base(node).catch(() => ({}));
    if (!container.isConnected) return;
    const sha = (await post("bind", { name })).sha256;
    const { items } = await memories(
      sha,
      ckpt.ckpt_sha256,
      session.draft.engine,
    );
    if (items.length)
      hint.textContent =
        (ckpt.name ? "个人值 · " + short(ckpt.name) : "底模未知 · 仅参考") +
        "　" +
        items.map((i) => "M " + i.m + " / C " + i.c).join("、");
    const recommended = (await recommendations().catch(() => new Map())).get(
      name.replaceAll("\\", "/"),
    );
    if (recommended != null)
      hint.append(el("div", "Reader 建议 · M / C " + recommended));
  }
  setTimeout(() => {
    if (container.isConnected)
      suggest().catch(() => {
        hint.textContent = "无法核对个人值，请检查文件与本机连接";
      });
  }, 200);
});
