# LoraReader 服装系统设计方案

**日期**: 2026-02-08  
**状态**: 已确认，准备实施  
**作者**: Claude (基于用户需求)

---

## 1. 需求背景

用户习惯将一个 LoRA 角色的多套服装信息记录在备注(notes)中。目前的格式多样：

- `服装名: 提示词,提示词,提示词`
- 空行分隔的不同段落表示不同服装
- 不规范的格式（单换行等）

需要一个系统来：
1. **规范化管理**服装和对应的提示词
2. **可视化展示**多套服装，方便选择
3. **支持预览图**为每套服装配置专属图片
4. **智能识别**从现有图片中自动识别服装（可选，人工优先）
5. **兼容旧数据**同时支持新旧格式

---

## 2. 数据结构设计

### 2.1 配置文件格式 (config.json)

```json
{
  "activation_text": "1girl, character_name",
  "preferred_weight": 0.8,
  "notes": "兼容旧格式",
  "description": "人物描述",
  "civitai_link": "...",
  
  // 新增：服装数组
  "costumes": [
    {
      "name": "校服",
      "prompt": "school uniform, pleated skirt, white shirt",
      "previews": [
        "previews/character_name_01.png",
        "previews/character_name_02.png"
      ],
      "main_preview_index": 0,
      "is_auto_detected": false
    },
    {
      "name": "泳装",
      "prompt": "swimsuit, bikini, beach background",
      "previews": [
        "previews/character_name_03.png"
      ],
      "main_preview_index": 0,
      "is_auto_detected": true
    }
  ],
  
  // 新增：未分配的图片
  "unassigned_images": [
    "previews/character_name_04.png"
  ]
}
```

### 2.2 兼容性策略

**优先级（从高到低）：**
1. `costumes` 数组存在 → 直接使用
2. `notes` 可解析为服装 → 解析并升级
3. 都不存在 → 视为空服装列表

---

## 3. 用户界面设计

### 3.1 卡片展示 (LoraViewer.vue)

**位置**: 模型名称下方，元数据标签区域

**显示逻辑：**
- 0 套服装：不显示
- 1-9 套：显示 `👗 N套服装`
- 10+ 套：显示 `👗 9+套`

**样式：**
```css
.costume-badge {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  background: var(--accent-light);
  color: var(--accent-primary);
  border-radius: var(--radius-full);
  font-size: var(--text-xs);
  font-weight: var(--font-medium);
}
```

### 3.2 详情面板 - 服装区域 (LoraDetail.vue)

#### 非编辑模式

```
┌────────────────────────────────────────────┐
│ 👗 服装配置 (3套)              [编辑]  [?]  │
├────────────────────────────────────────────┤
│  [校服 ▼] [泳装] [便服]         [全部展开] │
├────────────────────────────────────────────┤
│                                            │
│  ┌────────────────────────────────────┐    │
│  │      [服装预览图区域]              │    │
│  │                                    │    │
│  │  [◀]     [大图预览]      [▶]      │    │
│  │                                    │    │
│  │  ●  ○  ○  (3张预览图指示器)       │    │
│  └────────────────────────────────────┘    │
│                                            │
│  校服                                      │
│  ───────────────────────────────────────   │
│  school uniform, pleated skirt, white      │
│  shirt, red ribbon, knee-high socks...     │
│                                            │
│  [📋 复制此服装]  [📋 复制完整提示词]     │
│                                            │
└────────────────────────────────────────────┘
```

**交互：**
- 点击服装标签切换显示
- 左右箭头切换预览图
- 指示器小圆点点击跳转
- 两个复制按钮：
  - "复制此服装" → 仅复制服装提示词
  - "复制完整提示词" → 触发词 + 服装提示词（自动去重）

#### 编辑模式

```
服装配置管理

├─ [🔍 自动识别] [➕ 添加服装] [📥 从Notes导入]
│
├─ 🏷️ 服装列表 (可拖拽排序)
│  ├─ 校服 ████████████████████  ●
│  ├─ 泳装 ██████████████        ○
│  └─ 便服 ████                   ○
│
├─ ✏️ 编辑当前服装: 校服
│  ├─ 服装名称
│  │   [校服                              ]
│  │
│  ├─ 提示词
│  │   [school uniform, pleated skirt...   ]
│  │   [                                   ]
│  │
│  ├─ 📷 预览图管理 (3张)
│  │   ┌─────┐ ┌─────┐ ┌─────┐
│  │   │ ★   │ │     │ │  +  │
│  │   └─────┘ └─────┘ └─────┘
│  │   主图     图2    添加
│  │
│  │   [从角色预览图选择... ▼]
│  │   [上传新图片]
│  │
│  └─ [删除此服装]
│
└─ 📁 未分配图片 (可分配给当前服装)
   ┌─────┐ ┌─────┐ ┌─────┐
   │     │ │     │ │     │
   └─────┘ └─────┘ └─────┘
   [分配 ▼]
```

**编辑功能：**
1. **添加服装**: 空白表单，用户填写名称和提示词
2. **从Notes导入**: 解析现有 notes 字段，自动创建服装
3. **自动识别**: 从所有预览图的 prompt 中聚类识别服装
4. **预览图管理**:
   - 点击缩略图查看大图
   - ★ 标记表示主预览图
   - 点击 ★ 可以切换主图
   - 点击 + 上传新图
   - 从下拉菜单选择角色的其他预览图
5. **未分配图片区**: 显示不在任何服装中的图片，可一键分配

---

## 4. 核心功能实现

### 4.1 旧数据解析器

```javascript
// utils/costumeParser.js

/**
 * 解析 notes 字段提取服装信息
 * 支持多种格式
 */
export function parseNotesToCostumes(notes) {
  if (!notes || typeof notes !== 'string') return [];
  
  const costumes = [];
  
  // 格式1: 使用冒号分隔 "服装名: 提示词"
  // 尝试匹配 "名称: 内容" 或 "名称：内容"
  const colonPattern = /^([^:\n]+)[:：]\s*(.+)$/gm;
  let match;
  let lastIndex = 0;
  
  while ((match = colonPattern.exec(notes)) !== null) {
    const name = match[1].trim();
    const prompt = match[2].trim();
    
    // 检查名称是否看起来像服装名（包含常见服装关键词或不太长）
    if (isLikelyCostumeName(name)) {
      costumes.push({
        name: name,
        prompt: prompt,
        previews: [],
        main_preview_index: 0,
        is_auto_detected: false,
        source: 'notes_colon'
      });
      lastIndex = colonPattern.lastIndex;
    }
  }
  
  // 如果冒号格式没解析出结果，尝试段落格式
  if (costumes.length === 0) {
    // 格式2: 空行分隔的段落
    const paragraphs = notes.split(/\n\s*\n/).filter(p => p.trim());
    
    for (const paragraph of paragraphs) {
      const lines = paragraph.split('\n').map(l => l.trim()).filter(l => l);
      if (lines.length > 0) {
        // 第一行作为名称（如果短），否则作为"服装N"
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
  // 名称不应该太长
  if (str.length > 30) return false;
  
  // 不应该包含太多逗号（像是提示词）
  if (str.split(',').length > 3) return false;
  
  // 可以包含常见服装关键词列表做验证
  const costumeKeywords = ['服', '装', '衣', 'dress', 'uniform', 'swimsuit', 
                          'bikini', 'wedding', 'casual', 'school', 'office'];
  
  return costumeKeywords.some(kw => str.toLowerCase().includes(kw)) || str.length <= 10;
}
```

### 4.2 自动识别算法

```javascript
// utils/costumeAutoDetect.js

/**
 * 从图片prompt中自动识别服装
 * @param {Array} images - 图片列表，每项包含prompt
 * @param {Array} existingCostumes - 已有服装（避免重复）
 * @returns {Array} 识别出的服装列表
 */
export function autoDetectCostumes(images, existingCostumes = []) {
  // 1. 提取所有服装相关关键词
  const costumeKeywords = [
    'uniform', 'swimsuit', 'bikini', 'dress', 'wedding dress',
    'casual', 'school uniform', 'office', 'sportswear', 'yukata',
    'kimono', 'maid', 'nurse', 'police', 'cheerleader'
  ];
  
  // 2. 为每张图片提取特征向量（简化版：关键词匹配）
  const imageFeatures = images.map(img => {
    const prompt = img.prompt?.toLowerCase() || '';
    const features = [];
    
    for (const keyword of costumeKeywords) {
      if (prompt.includes(keyword.toLowerCase())) {
        features.push(keyword);
      }
    }
    
    return {
      path: img.path,
      features: features,
      prompt: img.prompt
    };
  });
  
  // 3. 聚类相似图片（Jaccard相似度）
  const clusters = [];
  const threshold = 0.7; // 70%相似度阈值
  
  for (const img of imageFeatures) {
    let assigned = false;
    
    for (const cluster of clusters) {
      const similarity = calculateJaccardSimilarity(
        new Set(img.features),
        new Set(cluster.features)
      );
      
      if (similarity >= threshold) {
        cluster.images.push(img);
        // 合并特征
        cluster.features = [...new Set([...cluster.features, ...img.features])];
        assigned = true;
        break;
      }
    }
    
    if (!assigned) {
      clusters.push({
        features: [...img.features],
        images: [img]
      });
    }
  }
  
  // 4. 为每个聚类生成服装
  const detectedCostumes = clusters.map((cluster, index) => {
    // 生成服装名称
    const name = generateCostumeName(cluster.features, index);
    
    // 提取共有的提示词（取交集）
    const commonPrompt = extractCommonPrompt(
      cluster.images.map(img => img.prompt)
    );
    
    return {
      name: name,
      prompt: commonPrompt,
      previews: cluster.images.map(img => img.path),
      main_preview_index: 0,
      is_auto_detected: true,
      confidence: cluster.images.length // 图片数量作为置信度
    };
  });
  
  // 5. 过滤掉与现有服装过于相似的
  return filterDuplicateCostumes(detectedCostumes, existingCostumes);
}

function calculateJaccardSimilarity(setA, setB) {
  const intersection = new Set([...setA].filter(x => setB.has(x)));
  const union = new Set([...setA, ...setB]);
  return intersection.size / union.size;
}

function generateCostumeName(features, index) {
  // 基于特征生成名称
  if (features.length > 0) {
    // 取第一个特征作为基础
    const mainFeature = features[0];
    const translations = {
      'uniform': '制服',
      'swimsuit': '泳装',
      'bikini': '比基尼',
      'dress': '连衣裙',
      'wedding dress': '婚纱',
      'casual': '便服',
      'school uniform': '校服',
      'office': '职业装',
      'sportswear': '运动服',
      'yukata': '浴衣',
      'kimono': '和服',
      'maid': '女仆装',
      'nurse': '护士装',
      'police': '警服',
      'cheerleader': '啦啦队服'
    };
    return translations[mainFeature] || mainFeature;
  }
  return `服装${index + 1}`;
}
```

### 4.3 提示词合并工具

```javascript
// utils/promptMerger.js

/**
 * 合并触发词和服装提示词，自动去重
 * @param {string} activationText - 触发词
 * @param {string} costumePrompt - 服装提示词
 * @returns {string} 合并后的提示词
 */
export function mergePrompts(activationText, costumePrompt) {
  if (!activationText) return costumePrompt;
  if (!costumePrompt) return activationText;
  
  // 标准化：转为小写，分割为数组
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
    // 检查是否完全匹配或包含
    return !activationTags.some(actTag => 
      actTag === tag || tag.includes(actTag) || actTag.includes(tag)
    );
  });
  
  // 合并：触发词在前，服装提示词在后
  return [...activationTags, ...uniqueCostumeTags].join(', ');
}
```

---

## 5. API 设计（后端）

### 5.1 新增/修改接口

```python
# 保存服装配置
@app.route('/save-costumes', methods=['POST'])
def save_costumes():
    data = request.json
    path = data.get('path')
    lora_name = data.get('lora_name')
    costumes = data.get('costumes', [])
    
    # 保存到 config.json
    # ...
    return jsonify({"success": True})

# 自动识别服装
@app.route('/auto-detect-costumes', methods=['POST'])
def auto_detect_costumes():
    data = request.json
    path = data.get('path')
    lora_name = data.get('lora_name')
    
    # 获取该角色的所有预览图和prompt
    # 运行识别算法
    # ...
    return jsonify({
        "costumes": detected_costumes,
        "unassigned_images": unassigned
    })

# 分配图片到服装
@app.route('/assign-image-to-costume', methods=['POST'])
def assign_image_to_costume():
    data = request.json
    # 移动或复制图片路径到服装配置
    # ...
    return jsonify({"success": True})
```

---

## 6. 实现计划

### Phase 1: 基础设施
- [ ] 创建 costumeParser.js（解析旧notes）
- [ ] 创建 costumeUtils.js（合并提示词等工具）
- [ ] 更新 config 保存逻辑（支持 costumes 字段）

### Phase 2: 卡片展示
- [ ] LoraViewer 组件添加服装数量徽章
- [ ] 使用解析器在加载时自动转换旧数据

### Phase 3: 详情面板 - 展示模式
- [ ] 创建 CostumeDisplay 组件
- [ ] 实现服装切换标签
- [ ] 集成现有的预览图切换逻辑
- [ ] 实现复制按钮（单服装 / 完整）

### Phase 4: 详情面板 - 编辑模式
- [ ] 创建 CostumeEditor 组件
- [ ] 实现服装增删改
- [ ] 实现预览图管理（上传、选择、设为主图）
- [ ] 实现从Notes导入功能
- [ ] 实现未分配图片区

### Phase 5: 自动识别（可选）
- [ ] 后端实现 auto_detect_costumes API
- [ ] 前端添加"自动识别"按钮

### Phase 6: 测试与优化
- [ ] 测试各种旧notes格式的解析
- [ ] 测试大数据量下的性能
- [ ] 移动端适配检查

---

## 7. 界面预览图

（此处应有设计稿截图，实际开发时可用 Figma 或手绘）

---

## 8. 风险评估

| 风险 | 概率 | 影响 | 缓解措施 |
|------|------|------|----------|
| 旧数据解析不准确 | 中 | 高 | 提供"从Notes导入"按钮，让用户确认后再保存 |
| 预览图路径管理复杂 | 低 | 中 | 使用相对路径，保持与现有系统一致 |
| 性能问题（大量服装） | 低 | 中 | 虚拟滚动或分页，但N<50时应该没问题 |
| 用户不习惯新系统 | 中 | 低 | 保留 notes 字段兼容性，渐进式引导 |

---

## 9. 验收标准

- [ ] 现有 LoRA 的 notes 能正确解析并显示服装数量徽章
- [ ] 点击服装徽章进入详情面板能看到所有服装
- [ ] 能为每套服装添加、删除、更换预览图
- [ ] 能复制单服装提示词和完整提示词（触发词+服装）
- [ ] 编辑模式能正常增删改服装
- [ ] 新 LoRA 在编辑时有引导添加服装
- [ ] 不会丢失或损坏现有 config 数据

---

**下一步**: 使用 `writing-plans` skill 创建详细的实施计划
