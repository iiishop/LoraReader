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

### 从画廊到配方

1. **选目录**，递归扫描后用文件夹、搜索和筛选缩小范围。打开预览查看 A1111 或支持的 ComfyUI 生成参数。
2. **组合配方 → 新建配方**，搜索并加入成员。拖动滑块或聚焦数值框用滚轮精调，范围 0.10–1.50，步进 0.05。跨系列会提醒，仍可复制。
3. **复制 WebUI** 会写入正向文本。负向独立复制。切到 **ComfyUI 清单** 可对照填写节点，清单无法直接导入工作流。
4. **保存后拖入效果图**，选 A / B 联动放大。调权仅更新提示词。效果图单独落盘，删除需要确认，至少保留最后一张。
5. **库体检** 会列出缺图、缺触发词或备注的模型。疑似重复按大小与头部摘要分组，需自行核对，程序不会自动删除模型。

## English

A local desktop gallery and recipe book for `.safetensors`. Search a folder, inspect an image, then keep the exact order, weights and prompts behind a mix. No GPU or inference service required.

1. **Choose a library** (选择 LoRA 文件夹). Filter by family, Dim or Alpha. Open a preview to inspect supported A1111 and ComfyUI metadata in PNG or WebP files.
2. **Create a recipe** (组合配方 → 新建配方). Add models in order. Drag a slider or focus the number and scroll to adjust in steps of 0.05 from 0.10 to 1.50.
3. **Copy WebUI** (复制 WebUI) for positive text. Copy the negative prompt separately. The ComfyUI checklist is plain text for manual node setup. Mixed families show a warning.
4. **Save and compare** (保存配方 → 添加效果图). Drop existing images and zoom A and B together. Weight changes update text only. Image changes persist independently. The last image is protected.
5. **Check library health** (库体检). Jump to missing previews, triggers and notes. Matching size and header digest suggest possible duplicates. Review the files yourself. No automatic model deletion.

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

**本机样例 / Local sample** · Linux, Python 3.13, warm cache, median of seven runs. A synthetic 49-byte JSON header took ~0.005 ms per read (1,000 reads per run). A warm scan of 1,000 header-only files took ~34 ms. 本机合成小文件头读取达到亚毫秒级，热扫描不含界面、图片解码或首次建库，实际耗时随磁盘和数据变化。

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

### Roadmap & license / 路线与许可

- [x] Local gallery and metadata inspection / 本地画廊与参数检查
- [x] Recipe workbench and diagnostics / 配方工作台与库体检
- [ ] Cross-platform native-window verification / 跨平台原生窗口验证

Source is public. An MIT license has not been declared in this repository. 源码公开，MIT 授权尚待仓库所有者确认。
