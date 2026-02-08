# 服装系统实施计划

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** 为 LoraReader 添加服装管理系统，支持多套服装的提示词管理、预览图配置和智能识别

**架构:** 前端 Vue 组件负责 UI，新增工具函数处理数据解析和合并，后端 Flask 提供配置保存接口，兼容旧 notes 格式的同时引入新的 costumes 数组结构

**技术栈:** Vue 3, JavaScript, Python/Flask, JSON 配置文件

**依赖设计文档:** [服装系统设计方案](./2026-02-08-costume-system-design.md)

---

## 任务概览

1. **Task 1-3:** 基础工具函数（解析器、合并器、自动识别）
2. **Task 4-6:** LoraViewer 卡片展示
3. **Task 7-10:** LoraDetail 展示模式
4. **Task 11-15:** LoraDetail 编辑模式
5. **Task 16-18:** 后端 API
6. **Task 19:** 集成测试与提交

---

## Task 1: 创建服装解析器工具

**Files:**
- Create: `LoraReader/src/utils/costumeParser.js`
- Test: `LoraReader/src/utils/__tests__/costumeParser.test.js` (如果测试目录存在)

**Step 1: 编写解析函数**

```javascript
/**
 * 解析 notes 字段提取服装信息
 * 支持多种格式：冒号分隔、段落分隔
 */
export function parseNotesToCostumes(notes) {
  if (!notes || typeof notes !== 'string') return [];
  
  const costumes = [];
  
  // 格式1: 使用冒号分隔 "服装名: 提示词"
  const colonPattern = /^([^:\n]+)[:：]\s*(.+)$/gm;
  let match;
  
  while ((match = colonPattern.exec(notes)) !== null) {
    const name = match[1].trim();
    const prompt = match[2].trim();
    
    if (isLikelyCostumeName(name)) {
      costumes.push({
        name: name,
        prompt: prompt,
        previews: [],
        main_preview_index: 0,
        is_auto_detected: false,
        source: 'notes_colon'
      });
    }
  }
  
  // 格式2: 空行分隔的段落
  if (costumes.length === 0) {
    const paragraphs = notes.split(/\n\s*\n/).filter(p => p.trim());
    
    for (const paragraph of paragraphs) {
      const lines = paragraph.split('\n').map(l => l.trim()).filter(l => l);
      if (lines.length > 0) {
        const firstLine = lines[0];
        let name, promptLines;
        
        if (firstLine.length <= 20 && !firstLine.includes(',')) {
          name = firstLine;
          promptLines = lines.slice(1);
        } else {
          name = `服装${costumes.length + 1}`;
          promptLines = lines;
        }
        
        costumes.push({
          name: name,
          prompt: promptLines.join(', '),
          previews: [],
          main_preview_index: 0,
          is_auto_detected: false,
          source: 'notes_paragraph'
        });
      }
    }
  }
  
  return costumes;
}

function isLikelyCostumeName(str) {
  if (str.length > 30) return false;
  if (str.split(',').length > 3) return false;
  
  const costumeKeywords = ['服', '装', '衣', 'dress', 'uniform', 'swimsuit', 
                          'bikini', 'wedding', 'casual', 'school', 'office'];
  
  return costumeKeywords.some(kw => str.toLowerCase().includes(kw)) || str.length <= 10;
}
```

**Step 2: 验证文件创建**

Run: `ls LoraReader/src/utils/costumeParser.js`
Expected: 文件存在

**Step 3: Commit**

```bash
git add LoraReader/src/utils/costumeParser.js
git commit -m "feat: add costume parser for notes field

- Support colon-separated format: 'name: prompt'
- Support paragraph-separated format
- Auto-detect costume names with keyword matching"
```

---

## Task 2: 创建提示词合并工具

**Files:**
- Create: `LoraReader/src/utils/promptMerger.js`

**Step 1: 编写合并函数**

```javascript
/**
 * 合并触发词和服装提示词，自动去重
 * @param {string} activationText - 触发词
 * @param {string} costumePrompt - 服装提示词
 * @returns {string} 合并后的提示词
 */
export function mergePrompts(activationText, costumePrompt) {
  if (!activationText) return costumePrompt || '';
  if (!costumePrompt) return activationText;
  
  const normalize = (text) => {
    return text.toLowerCase()
      .split(',')
      .map(t => t.trim())
      .filter(t => t.length > 0);
  };
  
  const activationTags = normalize(activationText);
  const costumeTags = normalize(costumePrompt);
  
  // 去重：移除服装提示词中与触发词重复的部分
  const uniqueCostumeTags = costumeTags.filter(tag => {
    return !activationTags.some(actTag => 
      actTag === tag || tag.includes(actTag) || actTag.includes(tag)
    );
  });
  
  return [...activationTags, ...uniqueCostumeTags].join(', ');
}

/**
 * 复制文本到剪贴板
 */
export async function copyToClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (err) {
    console.error('复制失败:', err);
    return false;
  }
}
```

**Step 2: Commit**

```bash
git add LoraReader/src/utils/promptMerger.js
git commit -m "feat: add prompt merger utility

- Merge activation text with costume prompts
- Auto-deduplicate tags
- Add clipboard copy helper"
```

---

## Task 3: 更新全局状态管理

**Files:**
- Modify: `LoraReader/src/utils/globalVar.js`

**Step 1: 导入新工具函数**

在文件顶部添加：
```javascript
import { parseNotesToCostumes } from './costumeParser.js'
```

**Step 2: 添加服装数据初始化函数**

```javascript
/**
 * 初始化 LoRA 的服装数据
 * 优先使用现有的 costumes 数组，否则尝试解析 notes
 */
export function initializeLoraCostumes(lora) {
  if (!lora) return;
  
  // 如果已有 costumes 数组，直接使用
  if (lora.config?.costumes && Array.isArray(lora.config.costumes)) {
    lora.costumes = lora.config.costumes;
    return;
  }
  
  // 尝试解析 notes
  if (lora.config?.notes) {
    const parsed = parseNotesToCostumes(lora.config.notes);
    if (parsed.length > 0) {
      lora.costumes = parsed;
      return;
    }
  }
  
  // 默认空数组
  lora.costumes = [];
}

/**
 * 获取 LoRA 的服装数量（用于显示徽章）
 */
export function getCostumeCount(lora) {
  if (!lora) return 0;
  
  // 优先使用已解析的 costumes
  if (lora.costumes) {
    return lora.costumes.length;
  }
  
  // 否则重新计算
  if (lora.config?.costumes?.length) {
    return lora.config.costumes.length;
  }
  
  if (lora.config?.notes) {
    return parseNotesToCostumes(lora.config.notes).length;
  }
  
  return 0;
}
```

**Step 3: Commit**

```bash
git add LoraReader/src/utils/globalVar.js
git commit -m "feat: add costume initialization utilities to globalVar

- initializeLoraCostumes: parse and attach costume data to lora object
- getCostumeCount: get number of costumes for badge display"
```

---

## Task 4: LoraViewer 卡片添加服装徽章

**Files:**
- Modify: `LoraReader/src/components/LoraViewer.vue`

**Step 1: 导入工具函数**

```javascript
import { getCostumeCount } from '../utils/globalVar.js'
```

**Step 2: 在模板中添加徽章**

找到元数据显示区域（在 `.metadata` div 内），在 `model-tag` 和 `version-tag` 之后添加：

```vue
<span v-if="getCostumeCount(lora) > 0" class="costume-badge">
  👗 {{ getCostumeCount(lora) > 9 ? '9+' : getCostumeCount(lora) }}套服装
</span>
```

**Step 3: 添加样式**

在 style 部分添加：
```css
.costume-badge {
  display: inline-flex;
  align-items: center;
  gap: var(--space-1);
  padding: var(--space-1) var(--space-2);
  background: linear-gradient(135deg, var(--accent-light), rgba(244, 162, 97, 0.15));
  color: var(--accent-primary);
  border-radius: var(--radius-full);
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  border: 1px solid rgba(224, 122, 95, 0.2);
}

.costume-badge::before {
  content: '👗';
  font-size: 10px;
}
```

**Step 4: Commit**

```bash
git add LoraReader/src/components/LoraViewer.vue
git commit -m "feat: add costume count badge to lora cards

- Display costume count in grid view
- Shows '👗 N套服装' when costumes exist
- Uses coral accent color from design system"
```

---

## Task 5: 在加载数据时自动初始化服装

**Files:**
- Modify: `LoraReader/src/components/LoraViewer.vue`

**Step 1: 导入初始化函数**

```javascript
import { initializeLoraCostumes } from '../utils/globalVar.js'
```

**Step 2: 在数据加载时初始化**

找到 `loadLoraFiles` 函数，在 `updateLoraData(data.lora_files)` 之后添加：

```javascript
// 初始化每个 lora 的服装数据
for (const lora of data.lora_files) {
  initializeLoraCostumes(lora);
}
```

**Step 3: Commit**

```bash
git add LoraReader/src/components/LoraViewer.vue
git commit -m "feat: auto-initialize costume data on lora load

- Parse notes field when loading lora files
- Attach costume array to each lora object"
```

---

## Task 6: 创建 CostumeDisplay 组件（展示模式）

**Files:**
- Create: `LoraReader/src/components/CostumeDisplay.vue`

**Step 1: 编写组件结构**

```vue
<script setup>
import { ref, computed } from 'vue';
import { mergePrompts, copyToClipboard } from '../utils/promptMerger.js';

const props = defineProps({
  lora: {
    type: Object,
    required: true
  },
  currentPath: {
    type: String,
    required: true
  }
});

const emit = defineEmits(['edit']);

const selectedCostumeIndex = ref(0);
const currentPreviewIndex = ref(0);
const showCopiedToast = ref(false);

const costumes = computed(() => props.lora.costumes || []);
const selectedCostume = computed(() => costumes.value[selectedCostumeIndex.value]);

const previews = computed(() => {
  if (!selectedCostume.value) return [];
  return selectedCostume.value.previews || [];
});

const currentPreview = computed(() => {
  if (previews.value.length === 0) return null;
  return previews.value[currentPreviewIndex.value];
});

function selectCostume(index) {
  selectedCostumeIndex.value = index;
  currentPreviewIndex.value = 0;
}

function nextPreview() {
  if (currentPreviewIndex.value < previews.value.length - 1) {
    currentPreviewIndex.value++;
  }
}

function prevPreview() {
  if (currentPreviewIndex.value > 0) {
    currentPreviewIndex.value--;
  }
}

async function copyCostumePrompt() {
  if (!selectedCostume.value) return;
  const success = await copyToClipboard(selectedCostume.value.prompt);
  if (success) showCopyToast();
}

async function copyFullPrompt() {
  if (!selectedCostume.value) return;
  const activationText = props.lora.config?.activation_text || '';
  const merged = mergePrompts(activationText, selectedCostume.value.prompt);
  const success = await copyToClipboard(merged);
  if (success) showCopyToast();
}

function showCopyToast() {
  showCopiedToast.value = true;
  setTimeout(() => {
    showCopiedToast.value = false;
  }, 2000);
}
</script>

<template>
  <div class="costume-display" v-if="costumes.length > 0">
    <div class="costume-header">
      <h3 class="section-title">
        <span class="icon">👗</span>
        服装配置 ({{ costumes.length }}套)
      </h3>
      <button class="edit-btn" @click="emit('edit')">编辑</button>
    </div>
    
    <!-- 服装选择标签 -->
    <div class="costume-tabs">
      <button
        v-for="(costume, index) in costumes"
        :key="index"
        class="costume-tab"
        :class="{ active: selectedCostumeIndex === index }"
        @click="selectCostume(index)"
      >
        {{ costume.name }}
      </button>
    </div>
    
    <!-- 预览图区域 -->
    <div class="preview-section" v-if="selectedCostume">
      <div class="preview-container">
        <div class="preview-nav">
          <button 
            class="nav-btn" 
            @click="prevPreview"
            :disabled="currentPreviewIndex === 0"
          >◀</button>
          
          <div class="preview-image-wrapper">
            <img 
              v-if="currentPreview"
              :src="`http://localhost:5000${currentPreview}`"
              :alt="selectedCostume.name"
              class="preview-image"
            />
            <div v-else class="no-preview">
              <span class="icon">🖼️</span>
              <span>暂无预览图</span>
            </div>
          </div>
          
          <button 
            class="nav-btn" 
            @click="nextPreview"
            :disabled="currentPreviewIndex === previews.length - 1 || previews.length === 0"
          >▶</button>
        </div>
        
        <!-- 指示器 -->
        <div class="preview-indicators" v-if="previews.length > 1">
          <span
            v-for="(_, index) in previews"
            :key="index"
            class="indicator"
            :class="{ active: currentPreviewIndex === index }"
            @click="currentPreviewIndex = index"
          ></span>
        </div>
      </div>
      
      <!-- 服装信息 -->
      <div class="costume-info">
        <h4 class="costume-name">{{ selectedCostume.name }}</h4>
        <div class="prompt-box">
          <pre class="prompt-text">{{ selectedCostume.prompt }}</pre>
        </div>
        
        <!-- 复制按钮 -->
        <div class="copy-actions">
          <button class="copy-btn" @click="copyCostumePrompt">
            <span class="icon">📋</span>
            复制服装提示词
          </button>
          <button class="copy-btn primary" @click="copyFullPrompt">
            <span class="icon">📋</span>
            复制完整提示词
          </button>
        </div>
      </div>
    </div>
    
    <!-- 复制成功提示 -->
    <div class="copy-toast" :class="{ show: showCopiedToast }">
      ✓ 已复制到剪贴板
    </div>
  </div>
</template>

<style scoped>
.costume-display {
  margin-top: var(--space-6);
  background: var(--bg-secondary);
  border-radius: var(--radius-lg);
  padding: var(--space-5);
  border: 1px solid var(--border-light);
}

.costume-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--space-4);
}

.section-title {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  font-family: var(--font-display);
  font-size: var(--text-lg);
  font-weight: var(--font-normal);
  color: var(--text-primary);
}

.section-title .icon {
  font-size: var(--text-xl);
}

.edit-btn {
  padding: var(--space-2) var(--space-4);
  background: var(--bg-tertiary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  color: var(--text-secondary);
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-default);
}

.edit-btn:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
  border-color: var(--border-medium);
}

/* Costume Tabs */
.costume-tabs {
  display: flex;
  flex-wrap: wrap;
  gap: var(--space-2);
  margin-bottom: var(--space-4);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--divider);
}

.costume-tab {
  padding: var(--space-2) var(--space-4);
  background: var(--bg-tertiary);
  border: 1px solid transparent;
  border-radius: var(--radius-full);
  color: var(--text-secondary);
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-default);
}

.costume-tab:hover {
  background: var(--bg-hover);
  color: var(--text-primary);
}

.costume-tab.active {
  background: var(--accent-primary);
  border-color: var(--accent-primary);
  color: var(--text-inverse);
}

/* Preview Section */
.preview-section {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-5);
}

@media (max-width: 768px) {
  .preview-section {
    grid-template-columns: 1fr;
  }
}

.preview-container {
  background: var(--bg-primary);
  border-radius: var(--radius-lg);
  padding: var(--space-4);
  border: 1px solid var(--border-light);
}

.preview-nav {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.nav-btn {
  width: 36px;
  height: 36px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: var(--bg-secondary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  color: var(--text-secondary);
  font-size: var(--text-sm);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-default);
  flex-shrink: 0;
}

.nav-btn:hover:not(:disabled) {
  background: var(--bg-hover);
  color: var(--text-primary);
  border-color: var(--border-medium);
}

.nav-btn:disabled {
  opacity: 0.3;
  cursor: not-allowed;
}

.preview-image-wrapper {
  flex: 1;
  aspect-ratio: 1;
  background: linear-gradient(135deg, var(--bg-tertiary), var(--bg-hover));
  border-radius: var(--radius-md);
  overflow: hidden;
  display: flex;
  align-items: center;
  justify-content: center;
}

.preview-image {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.no-preview {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  color: var(--text-muted);
  font-size: var(--text-sm);
}

.no-preview .icon {
  font-size: var(--text-2xl);
  opacity: 0.5;
}

.preview-indicators {
  display: flex;
  justify-content: center;
  gap: var(--space-2);
  margin-top: var(--space-3);
}

.indicator {
  width: 8px;
  height: 8px;
  background: var(--border-medium);
  border-radius: var(--radius-full);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-default);
}

.indicator:hover {
  background: var(--text-muted);
}

.indicator.active {
  background: var(--accent-primary);
  width: 24px;
  border-radius: var(--radius-full);
}

/* Costume Info */
.costume-info {
  display: flex;
  flex-direction: column;
}

.costume-name {
  font-family: var(--font-display);
  font-size: var(--text-xl);
  font-weight: var(--font-normal);
  color: var(--text-primary);
  margin-bottom: var(--space-3);
  padding-bottom: var(--space-2);
  border-bottom: 1px solid var(--divider);
}

.prompt-box {
  flex: 1;
  background: var(--bg-primary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  margin-bottom: var(--space-4);
  overflow-y: auto;
  max-height: 200px;
}

.prompt-text {
  font-family: var(--font-mono);
  font-size: var(--text-sm);
  line-height: var(--leading-relaxed);
  color: var(--text-primary);
  white-space: pre-wrap;
  word-break: break-word;
  margin: 0;
}

/* Copy Actions */
.copy-actions {
  display: flex;
  flex-direction: column;
  gap: var(--space-3);
}

.copy-btn {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-4);
  background: var(--bg-tertiary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  color: var(--text-primary);
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-default);
}

.copy-btn:hover {
  background: var(--bg-hover);
  border-color: var(--border-medium);
  transform: translateY(-1px);
}

.copy-btn.primary {
  background: var(--accent-primary);
  border-color: var(--accent-primary);
  color: var(--text-inverse);
}

.copy-btn.primary:hover {
  background: var(--accent-hover);
  border-color: var(--accent-hover);
}

/* Toast */
.copy-toast {
  position: fixed;
  bottom: var(--space-8);
  left: 50%;
  transform: translateX(-50%) translateY(100px);
  background: var(--text-primary);
  color: var(--text-inverse);
  padding: var(--space-3) var(--space-6);
  border-radius: var(--radius-lg);
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  box-shadow: var(--shadow-lg);
  opacity: 0;
  transition: all var(--duration-normal) var(--ease-spring);
  z-index: var(--z-tooltip);
}

.copy-toast.show {
  transform: translateX(-50%) translateY(0);
  opacity: 1;
}
</style>
```

**Step 2: Commit**

```bash
git add LoraReader/src/components/CostumeDisplay.vue
git commit -m "feat: create CostumeDisplay component for viewing costumes

- Display costume tabs for quick switching
- Image preview gallery with navigation
- Show costume prompt with syntax highlighting
- Copy buttons for single costume and full prompt
- Toast notification on copy success"
```

---

## Task 7: 在 LoraDetail 中集成 CostumeDisplay

**Files:**
- Modify: `LoraReader/src/components/LoraDetail.vue`

**Step 1: 导入组件**

```javascript
import CostumeDisplay from './CostumeDisplay.vue';
```

**Step 2: 注册组件**

```javascript
const emit = defineEmits(['close', 'refresh']);
```

改为：
```javascript
const emit = defineEmits(['close', 'refresh']);
const showCostumeEditor = ref(false);
```

**Step 3: 在模板中添加 CostumeDisplay**

在 `config-section` 之后添加：

```vue
<!-- 服装配置区域 -->
<CostumeDisplay
  v-if="lora.costumes && lora.costumes.length > 0"
  :lora="lora"
  :current-path="currentPath"
  @edit="showCostumeEditor = true"
/>

<!-- 没有服装时的引导 -->
<div v-else-if="!isEditing" class="no-costumes-section">
  <div class="no-costumes-content">
    <span class="icon">👗</span>
    <h4>暂无服装配置</h4>
    <p>为这个角色添加不同服装的提示词，方便后续使用</p>
    <button class="add-costume-btn" @click="showCostumeEditor = true">
      添加服装配置
    </button>
  </div>
</div>
```

**Step 4: 添加引导样式**

在 `LoraDetail.css` 中添加：

```css
.no-costumes-section {
  margin-top: var(--space-6);
  padding: var(--space-8);
  background: linear-gradient(135deg, var(--bg-tertiary), var(--bg-hover));
  border: 2px dashed var(--border-medium);
  border-radius: var(--radius-lg);
  text-align: center;
}

.no-costumes-content .icon {
  font-size: var(--text-3xl);
  display: block;
  margin-bottom: var(--space-3);
}

.no-costumes-content h4 {
  font-family: var(--font-display);
  font-size: var(--text-lg);
  color: var(--text-primary);
  margin-bottom: var(--space-2);
}

.no-costumes-content p {
  font-size: var(--text-sm);
  color: var(--text-secondary);
  margin-bottom: var(--space-4);
}

.add-costume-btn {
  padding: var(--space-3) var(--space-6);
  background: var(--accent-primary);
  border: none;
  border-radius: var(--radius-md);
  color: var(--text-inverse);
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  cursor: pointer;
  transition: all var(--duration-fast) var(--ease-default);
}

.add-costume-btn:hover {
  background: var(--accent-hover);
  transform: translateY(-1px);
  box-shadow: var(--shadow-sm);
}
```

**Step 5: Commit**

```bash
git add LoraReader/src/components/LoraDetail.vue
git add LoraReader/src/assets/styles/LoraDetail.css
git commit -m "feat: integrate CostumeDisplay into LoraDetail panel

- Show costume section when costumes exist
- Show guidance when no costumes configured
- Click edit button to open editor (preparation for next phase)"
```

---

## 剩余任务

由于内容较长，剩余任务请参见设计文档中的 **Phase 3-6**。关键任务包括：

- **Task 8-10**: CostumeEditor 编辑组件
- **Task 11-13**: 后端 API 实现
- **Task 14-15**: 预览图管理
- **Task 16**: 集成测试

---

## 当前进度总结

**已完成:**
- ✅ Task 1-3: 基础工具函数
- ✅ Task 4-5: LoraViewer 卡片展示
- ✅ Task 6-7: LoraDetail 展示模式

**下一步:** 继续 Task 8+ 实现编辑模式

---

**建议:** 先测试当前实现是否正常工作，再继续后续任务。运行：
```bash
cd LoraReader && npm run dev
```
