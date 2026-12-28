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
  if (!notes || typeof notes !== 'string') {
    console.log('[parseNotesToCostumes] Invalid notes:', notes);
    return [];
  }
  
  console.log('[parseNotesToCostumes] Input notes length:', notes.length);
  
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
      console.log('[parseNotesToCostumes] Colon format found:', name);
    }
  }
  
  // 如果冒号格式没解析出结果，尝试段落格式
  if (costumes.length === 0) {
    console.log('[parseNotesToCostumes] Trying paragraph format');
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
        console.log('[parseNotesToCostumes] Paragraph format found:', name);
      }
    }
  }
  
  // 如果还是没解析出，尝试单换行格式（不太标准，作为fallback）
  if (costumes.length === 0) {
    console.log('[parseNotesToCostumes] Trying single line format');
    const lines = notes.split('\n').map(l => l.trim()).filter(l => l);
    
    // 每一行都可能是一套服装（如果包含英文或中文，且看起来像提示词）
    if (lines.length > 0) {
      for (const line of lines) {
        // 每一行作为一套服装的提示词
        // 名称从提示词生成（取前几个单词或字符）
        let name = '';
        
        // 从英文提示词提取名称（取第一个单词或前几个字符）
        const words = line.split(/[\s,]+/).filter(w => w);
        if (words.length > 0) {
          // 英文单词通常是第一个单词
          const firstWord = words[0];
          if (firstWord.length <= 20) {
            // 首字母大写
            name = firstWord.charAt(0).toUpperCase() + firstWord.slice(1);
          } else {
            // 如果第一个单词太长，取前10个字符
            name = firstWord.substring(0, 10);
          }
        }
        
        // 如果生成的名称为空，使用通用名称
        if (!name) {
          name = `服装${costumes.length + 1}`;
        }
        
        costumes.push({
          name: name,
          prompt: line,
          previews: [],
          main_preview_index: 0,
          is_auto_detected: false,
          source: 'notes_single_line'
        });
        console.log('[parseNotesToCostumes] Single line format found:', name);
      }
    }
  }
  
  console.log('[parseNotesToCostumes] Total costumes found:', costumes.length);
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
 * 现在已移除character限制，所有LoRA都可以使用服装系统
 * @param {Object} lora - LoRA对象
 * @returns {boolean}
 */
export function isCharacterLora(lora) {
   // 移除character限制，允许所有LoRA使用服装系统
   return lora ? true : false;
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
   const existingCostumesMap = new Map(); // 按名称映射已有的costumes，用于保留信息
   
   // 如果已有costumes，先将其存到map中（用于后续合并）
   if (lora.config?.costumes && Array.isArray(lora.config.costumes)) {
     for (const costume of lora.config.costumes) {
       existingCostumesMap.set(costume.name.toLowerCase(), costume);
     }
   }
   
   // 1. 首先添加默认服装（触发词）
   const defaultCostume = createDefaultCostume(lora.config?.activation_text);
   if (defaultCostume) {
     costumes.push(defaultCostume);
   }
   
   // 2. 解析notes中的其他服装
   if (lora.config?.notes) {
     const parsed = parseNotesToCostumes(lora.config.notes);
     
     // 合并：如果name在existingCostumesMap中，保留图片等信息
     for (const parsedCostume of parsed) {
       const costumeName = parsedCostume.name.toLowerCase();
       const existing = existingCostumesMap.get(costumeName);
       
       if (existing) {
         // 合并：保留existing的previews等信息，但更新prompt如果需要
         costumes.push({
           ...existing,
           name: parsedCostume.name, // 使用新的name
           prompt: parsedCostume.prompt || existing.prompt || parsedCostume.name, // 优先使用parsed的prompt
           is_auto_detected: parsedCostume.is_auto_detected,
           source: parsedCostume.source
         });
       } else {
         // 不存在，直接添加新的
         costumes.push(parsedCostume);
       }
     }
   }
   
   // 4. 归一化costumes：如果prompt为空，使用name作为prompt
   return normalizePrompts(costumes);
}

/**
 * 归一化costumes的prompt字段
 * 如果prompt为空，则使用name作为prompt
 * @param {Array} costumes - 服装数组
 * @returns {Array} 归一化后的服装数组
 */
function normalizePrompts(costumes) {
   return costumes.map(c => {
     // 如果prompt为空或仅空白，使用name作为prompt
     if (!c.prompt || !c.prompt.trim()) {
       return {
         ...c,
         prompt: c.name
       };
     }
     return c;
   });
}
