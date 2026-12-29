<div align="center">

# LoraReader 2.0

**从一张效果图，到一行可复用的 LoRA 配方。**<br>
**Find the look. Keep the mix. Copy the prompt.**

![Vue 3](https://img.shields.io/badge/Vue-3-42b883)
![GSAP](https://img.shields.io/badge/GSAP-3-8ed64c)
![PyWebView](https://img.shields.io/badge/PyWebView-desktop-6daee7)
![Zero PyTorch](https://img.shields.io/badge/PyTorch-zero_dependencies-ffc56b)
![uv](https://img.shields.io/badge/Python-uv-b695ff)

[中文](#中文) · [English](#english) · [Start / 启动](#start)

</div>

## 中文

在本机浏览 `.safetensors`，按基模型、维度和触发词找到候选，放大检查 PNG / WebP 参数，再把多枚 LoRA 组合成带权重、场景和效果图的配方。无需 PyTorch、GPU 或推理服务。

- **画廊** · 在网格和原比例瀑布流间切换，用「列密度」调整每行数量。点击目录行选择范围，箭头只展开或折叠。目录范围可选「仅当前目录」或「包含子目录」。Illustrious 筛选也包含旧 SDXL-Illustrious 和手动勾选「可用于 Illustrious」的模型。
- **原位详情** · 切换布局或密度时，可见卡片跟着重排。点卡片原位展开详情，按 Esc 逐层返回。开启系统减弱动效可跳过过渡。
- **扇形选装** · 在详情的扇形卡片上滚动选装，点图在同一详情框查看。按住左拖复制本体和服装词，右拖只复制服装词，按提示松开，回拉可取消。也可点击「复制本体＋服装」或「仅复制服装词」，或用 Tab 聚焦后按 Enter。
- **服装** · 搜索服装词，进入详情展开或收起原始备注。「管理服装」可增改、排序、选封面。「复制完整词」合并触发词与服装词，保留带权重的写法。
- **反查** · 大图 → 生成参数 → 已用 LoRA。点击名称跳到库内模型，同名时选路径。识别结果取决于图片保存的标签或节点。

### 从画廊到配方

1. **选目录**，递归扫描后用文件夹、搜索和筛选缩小范围。打开预览查看 A1111 或支持的 ComfyUI 生成参数。
2. **组合配方 → 新建配方**，搜索并加入成员。拖动滑块或聚焦数值框用滚轮精调，范围 0.10–1.50，步进 0.05。跨系列会提醒，仍可复制。
3. **复制 WebUI** 会写入正向文本。负向独立复制。切到 **ComfyUI 清单** 可对照填写节点，清单无法直接导入工作流。
4. **保存后拖入效果图**，选 A / B 联动放大。调权仅更新提示词。效果图单独落盘，删除需要确认，至少保留最后一张。单独使用「删除配方」并确认会连同配方效果图一起删除，模型文件保留。
5. **库体检** 会列出缺图、缺触发词或备注的模型。点击「补预览」打开对应详情。读取失败可重试，有上次结果时仍可查看。疑似重复按大小与头部摘要分组，需自行核对，程序不会自动删除模型。

## English

A local desktop gallery and recipe book for `.safetensors`. Search a folder, inspect an image, then keep the exact order, weights and prompts behind a mix. No GPU or inference service required.

- **Browse** · Switch between grid and original-aspect masonry (瀑布流). Click a folder row to select it. The arrow only toggles its children. Adjust column density (列密度) and include subfolders or limit results to the current folder. Illustrious also matches legacy SDXL-Illustrious and models marked compatible in the editor.
- **Inspect in place** · Visible cards move into position when you change layout or density. Click a card to expand it in place. Press Esc to go back one layer at a time. System reduced motion skips transitions.
- **Pick a costume** · Scroll over the fan in model details and click a card to inspect it in the same dialog. Drag until the release hint appears. Drag left to copy model triggers with the costume prompt or right for the costume prompt alone. Pull back to cancel, or use the two copy buttons with a click or Tab and Enter.
- **Manage costumes** · Search costume prompts, expand or collapse the original notes, then add, edit, reorder or choose covers in 管理服装. 复制完整词 merges triggers and costume prompts while preserving weighted tokens.
- **Trace a preview** · Open 生成参数 → 已用 LoRA and click a detected name to jump to its model. Choose a path for duplicates. Detection depends on embedded tags or workflow nodes.

1. **Choose a library** (选择 LoRA 文件夹). Filter by family, Dim or Alpha. Open a preview to inspect supported A1111 and ComfyUI metadata in PNG or WebP files.
2. **Create a recipe** (组合配方 → 新建配方). Add models in order. Drag a slider or focus the number and scroll to adjust in steps of 0.05 from 0.10 to 1.50.
3. **Copy WebUI** (复制 WebUI) for positive text. Copy the negative prompt separately. The ComfyUI checklist is plain text for manual node setup. Mixed families show a warning.
4. **Save and compare** (保存配方 → 添加效果图). Drop existing images and zoom A and B together. Weight changes update text only. Image changes persist independently. The last image is protected. Confirming 删除配方 removes the whole recipe and its images while keeping the models.
5. **Check library health** (库体检). Jump to missing previews, triggers and notes. Select 补预览 to open the model. If a refresh fails, you can retry while keeping any previous results in view. Matching size and header digest suggest possible duplicates. Review the files yourself. No automatic model deletion.

### One mix / 一组配方

```text
<lora:Mist Temple:0.8> <lora:Night Street:0.6>, mist, cinematic, lanterns, blue hour
```

### Under the hood / 工作方式

| Task / 任务 | Full model workflow / 常见重型流程 | LoraReader |
| --- | --- | --- |
| Inspect / 读取 | Load tensor weights / 加载张量 | Bounded JSON header, no PyTorch / 仅读有上限的文件头 |
| Reopen / 再打开 | Reparse all files / 全量解析 | SQLite incremental index / SQLite 增量索引 |
| Reproduce / 复用 | Separate metadata viewer / 切换工具 | In-gallery PNG Info / 画廊内查看参数 |
| Mix / 组合 | Rebuild prompts by hand / 手工重复拼接 | Saved weights, deduplicated triggers and A/B images / 保存权重、去重触发词与对比图 |

**识别 / Detection** · Flux · KREA2 · SDXL · Pony · Illustrious · NoobAI · SD1.5 · SD3 · MOSS · Qwen · Anima · Wan · Chroma. 指纹识别可手动修正，同系列也不保证生成效果。Family detection is heuristic and editable.

### Scan performance / 扫描实测

首次建库或模型变化时，最多两个工作线程并行准备数据，SQLite 由单线程写入。重扫按路径、修改时间和大小复用文件头，重新检查侧车与预览。小文件冷扫可能因线程开销变慢。

Up to two workers prepare assets for one SQLite writer. Rescans reuse headers by path, modification time and size while refreshing sidecars and previews. Thread overhead can outweigh the benefit for small files.

| Scan / 扫描 | Serial / 串行 `b9b3787` | Bounded / 有界并发 `bd99b15` | Headers parsed per version / 各版解析数 |
| --- | ---: | ---: | ---: |
| Empty index / 冷扫 | 91.7 ms | 140.3 ms | 1,000 |
| Unchanged / 热扫 | 47.5 ms | 28.9 ms | 0 |
| Add, resize and remove one each / 各增改删一份 | 46.4 ms | 31.5 ms | 2 |

Linux · Core i9-12900H · CPython 3.13.15 · 1,000 synthetic header-only models with legacy sidecars and previews. Median of seven alternating runs per revision of `index.scan`, OS cache retained, UI excluded. 同一千文件合成旧库，两版交替运行各七轮取中位数。冷扫清空索引，保留系统缓存，不含界面。不同磁盘、文件和版本间的其他变化也会影响结果。

## Start

安装 [uv](https://docs.astral.sh/uv/) 与 [Node.js](https://nodejs.org/)（建议 22.12+，含 npm），在仓库根目录运行。uv 管理 Python 3.11+ 和独立环境。首次运行需联网安装依赖。

Install uv and Node.js (22.12+ with npm recommended). Run from the repository root. uv manages Python 3.11+ and the project environment. First launch downloads dependencies.

**Windows**

```bat
start.bat
```

**Linux / macOS**

```sh
uv run --locked --no-dev app.py
```

**Browser fallback / 浏览器模式** · Requires no desktop window backend. 若缺少 PyWebView 图形后端，使用下列命令。打开 `http://127.0.0.1:5000`，输入本机绝对目录。Press Ctrl+C in the terminal to stop the local service.

```sh
uv run --locked --no-dev app.py --browser
```

Windows also accepts `start.bat --browser`. Append `--rebuild` to force a fresh frontend build. 首次、源码变更或构建产物变化时自动构建，其余启动复用缓存。A native window requires a working [PyWebView backend](https://pywebview.flowrl.com/).

### Files / 文件

```text
app.py          Local server and desktop window / 本地服务与桌面窗口
start.bat       Windows launcher / Windows 入口
lora_reader/    Header reader, SQLite index and API / 解析、索引与接口
LoraReader/     Vue 3 + TypeScript + GSAP client / 前端
tests/          Python and Chromium checks / 后端与浏览器回归
```

配置、索引与窗口尺寸位于用户主目录的 `.lorareader/`。模型侧车和预览保存在模型旁，配方位于所选库的 `LoraCombine/`。编辑旧库前建议备份。旧正向原文默认保留，无法定位的成员需重新关联。遇到版本冲突，先复制草稿，再重新打开核对。

Settings, indexes and window size live under `.lorareader/` in your home directory. Sidecars and previews sit beside models. Recipes live in the library’s `LoraCombine/` folder. Back up older libraries before editing. Legacy positive text is preserved until you opt into trigger merging. Relink unresolved members explicitly. On a version conflict, copy your draft before reopening.

### Tests / 回归测试

From the repository root in Bash / 从仓库根目录用 Bash 执行。The gallery suite includes workbench and masonry / 画廊入口已包含工作台和瀑布流。The legacy suite restarts the backend on a disposable library / 旧库联验会在临时库上重启后端。

```bash
set -e
uv sync --locked
uv run ruff check
uv run ruff format --check
uv run pytest -q
(cd LoraReader && npm ci && npm run typecheck && npm test && npm run build)
uv run --locked --with playwright==1.66.1 playwright install chromium
for suite in gallery costumes fan inspector parity legacy_integration; do
  PYTHONPATH=. uv run --locked --with playwright==1.66.1 python "tests/${suite}_browser.py"
done
```

On Linux, record the 1,200-asset run outside the repository with FFmpeg and libx264 installed. Use a fresh directory for each run. / Linux 下安装带 libx264 的 FFmpeg 后，可在仓库外录制 1200 张合成资产的动效并采集指标。每次使用新目录。

```bash
PYTHONPATH=. uv run --locked --with playwright==1.66.1 python tests/motion_baseline.py \
  --label after --record-video --out-dir ../motion-after

# Full UI comparison with path 1 video / 全应用截图与指标，录制选装路径
PYTHONPATH=. uv run --locked --with playwright==1.66.1 python tests/ui_baseline.py \
  --label after --scope all --record-video --out-dir ../ui-after
```

### Roadmap & license / 路线与许可

- [x] Local gallery and metadata inspection / 本地画廊与参数检查
- [x] Recipe workbench and diagnostics / 配方工作台与库体检
- [ ] Cross-platform native-window verification / 跨平台原生窗口验证

Source is public. An MIT license has not been declared in this repository. 源码公开，MIT 授权尚待仓库所有者确认。
