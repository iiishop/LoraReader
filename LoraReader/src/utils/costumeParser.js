/**
 * 解析 notes 字段提取服装信息
 * 支持多种格式：冒号分隔、段落分隔
 */

/**
 * 解析 notes 字段，提取服装信息
 * @param {string} notes - notes 字段内容
 * @returns {Array} 服装列表，每项包含 name, prompt, previews, main_preview_index, is_auto_detected
 */
export function parseNotesToCostumes(notes) {
  if (!notes || typeof notes !== 'string') return [];
  
  const costumes = [];
  
  // 格式1: 使用冒号分隔 "服装名: 提示词"
  // 尝试匹配 "名称: 内容" 或 "名称：内容"
  // 注意：对于冒号格式，我们信任用户的输入，不做过多的名称验证
  const colonPattern = /^([^:\n]+)[:：]\s*(.+)$/gm;
  let match;
  
  while ((match = colonPattern.exec(notes)) !== null) {
    const name = match[1].trim();
    const prompt = match[2].trim();
    
    // 冒号格式：只要名称不太离谱就接受
    // 名称不应该超过50个字符，不应该包含换行
    if (name.length > 0 && name.length <= 50 && !name.includes('\n')) {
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
  
  // 如果还是没解析出，尝试单换行格式（不太标准，作为fallback）
  if (costumes.length === 0) {
    const lines = notes.split('\n').map(l => l.trim()).filter(l => l);
    
    // 如果有多行，尝试每行作为一套服装
    if (lines.length > 1) {
      for (let i = 0; i < lines.length; i++) {
        const line = lines[i];
        // 如果行比较短且没有逗号，可能是名称
        if (line.length <= 15 && !line.includes(',')) {
          // 查看下一行是否是提示词
          if (i + 1 < lines.length) {
            costumes.push({
              name: line,
              prompt: lines[i + 1],
              previews: [],
              main_preview_index: 0,
              is_auto_detected: false,
              source: 'notes_line'
            });
            i++; // 跳过下一行
          }
        }
      }
    }
  }
  
  return costumes;
}

/**
 * 判断字符串是否可能是服装名称
 * @param {string} str - 待判断字符串
 * @returns {boolean}
 */
function isLikelyCostumeName(str) {
  // 名称不应该太长（放宽到50字符）
  if (str.length > 50) return false;
  
  // 不应该包含太多逗号（像是提示词）- 放宽到5个
  if (str.split(',').length > 5) return false;
  
  // 可以包含常见服装关键词列表做验证
  const costumeKeywords = [
    '服', '装', '衣', '裙', '裤', '衫', '套',
    'dress', 'uniform', 'swimsuit', 'bikini', 'wedding', 
    'casual', 'school', 'office', 'sportswear', 'yukata',
    'kimono', 'maid', 'nurse', 'police', 'cheerleader',
    'outfit', 'attire', 'clothing', 'costume', 'style'
  ];
  
  // 包含关键词，或者较短（<=15字符），或者是大写开头（可能是标题）
  const hasKeyword = costumeKeywords.some(kw => str.toLowerCase().includes(kw));
  const isShort = str.length <= 15;
  const isCapitalized = str[0] === str[0].toUpperCase();
  
  return hasKeyword || isShort || isCapitalized;
}

/**
 * 检测文本是否包含服装信息（用于快速判断）
 * @param {string} notes - notes 字段内容
 * @returns {boolean}
 */
export function hasCostumeInfo(notes) {
  if (!notes || typeof notes !== 'string') return false;
  
  // 检查是否包含冒号格式
  if (/^[^:\n]+[:：]\s*.+$/m.test(notes)) return true;
  
  // 检查是否有空行分隔（多个段落）
  if (notes.includes('\n\n')) return true;
  
  // 检查是否有服装关键词
  const costumeKeywords = [
    '服装', '衣服', ' dress', ' uniform', ' outfit'
  ];
  
  return costumeKeywords.some(kw => notes.toLowerCase().includes(kw));
}

/**
 * 规范化服装名称
 * @param {string} name - 原始名称
 * @returns {string} 规范化后的名称
 */
export function normalizeCostumeName(name) {
  return name.trim().replace(/[:：]\s*$/, '');
}

/**
 * 检测是否为人物类LoRA
 * 通过检查文件路径或名称是否包含character等关键词
 * @param {Object} lora - LoRA对象
 * @returns {boolean}
 */
export function isCharacterLora(lora) {
  if (!lora) return false;
  
  // 检查路径和名称
  const path = (lora.path || '').toLowerCase();
  const name = (lora.name || '').toLowerCase();
  const baseName = (lora.base_name || '').toLowerCase();
  
  // 人物类关键词
  const characterKeywords = [
    'character', 'char', '人物', '角色',
    'girl', 'boy', 'woman', 'man', 'lady', 'female', 'male',
    'person', 'people', 'original', 'oc'
  ];
  
  // 排除词（可能是风格、背景等非人物类）
  const excludeKeywords = [
    'style', 'background', 'scene', 'item', 'weapon', 'vehicle',
    '风格', '背景', '场景', '物品', '武器', '载具'
  ];
  
  const textToCheck = `${path} ${name} ${baseName}`;
  
  // 如果包含排除词，可能不是人物类
  const hasExclude = excludeKeywords.some(kw => textToCheck.includes(kw));
  if (hasExclude) return false;
  
  // 检查是否包含人物关键词
  return characterKeywords.some(kw => textToCheck.includes(kw));
}

/**
 * 创建默认服装（使用触发词）
 * @param {string} activationText - 触发词
 * @returns {Object|null} 默认服装对象
 */
export function createDefaultCostume(activationText) {
  if (!activationText || typeof activationText !== 'string') return null;
  
  const trimmed = activationText.trim();
  if (!trimmed) return null;
  
  return {
    name: '默认',
    prompt: trimmed,
    previews: [],
    main_preview_index: 0,
    is_auto_detected: true,
    is_default: true, // 标记为默认服装
    source: 'activation_text'
  };
}

/**
 * 初始化LoRA服装列表（包含自动创建默认服装）
 * @param {Object} lora - LoRA对象
 * @returns {Array} 完整的服装列表
 */
export function initializeCostumeList(lora) {
  if (!isCharacterLora(lora)) {
    return []; // 非人物类LoRA返回空数组
  }
  
  const costumes = [];
  
  // 1. 首先添加默认服装（触发词）
  const defaultCostume = createDefaultCostume(lora.config?.activation_text);
  if (defaultCostume) {
    costumes.push(defaultCostume);
  }
  
  // 2. 解析notes中的其他服装
  if (lora.config?.notes) {
    const parsed = parseNotesToCostumes(lora.config.notes);
    costumes.push(...parsed);
  }
  
  // 3. 合并已有的costumes（如果有）
  if (lora.config?.costumes && Array.isArray(lora.config.costumes)) {
    // 过滤掉默认服装（避免重复）
    const existingNonDefault = lora.config.costumes.filter(c => !c.is_default);
    
    // 合并时避免重复（基于名称）
    const existingNames = new Set(costumes.map(c => c.name.toLowerCase()));
    for (const costume of existingNonDefault) {
      if (!existingNames.has(costume.name.toLowerCase())) {
        costumes.push(costume);
        existingNames.add(costume.name.toLowerCase());
      }
    }
  }
  
  return costumes;
}
