/**
 * 提示词合并工具
 * 用于合并触发词和服装提示词
 */

/**
 * 合并触发词和服装提示词，自动去重
 * @param {string} activationText - 触发词
 * @param {string} costumePrompt - 服装提示词
 * @returns {string} 合并后的提示词
 */
export function mergePrompts(activationText, costumePrompt) {
  if (!activationText) return costumePrompt || '';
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
    return !activationTags.some(actTag => {
      // 完全匹配
      if (actTag === tag) return true;
      // 互相包含（处理子串情况）
      if (tag.includes(actTag) && actTag.length > 3) return true;
      if (actTag.includes(tag) && tag.length > 3) return true;
      return false;
    });
  });
  
  // 合并：触发词在前，服装提示词在后
  return [...activationTags, ...uniqueCostumeTags].join(', ');
}

/**
 * 复制文本到剪贴板
 * @param {string} text - 要复制的文本
 * @returns {Promise<boolean>} 是否复制成功
 */
export async function copyToClipboard(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (err) {
    console.error('复制失败:', err);
    
    // 降级方案：使用传统的复制方法
    try {
      const textarea = document.createElement('textarea');
      textarea.value = text;
      textarea.style.position = 'fixed';
      textarea.style.opacity = '0';
      document.body.appendChild(textarea);
      textarea.select();
      
      const success = document.execCommand('copy');
      document.body.removeChild(textarea);
      
      return success;
    } catch (e) {
      console.error('降级复制也失败:', e);
      return false;
    }
  }
}

/**
 * 格式化提示词，使其更易读
 * @param {string} prompt - 原始提示词
 * @param {number} maxLength - 最大显示长度
 * @returns {string} 格式化后的提示词
 */
export function formatPromptForDisplay(prompt, maxLength = 200) {
  if (!prompt) return '';
  
  if (prompt.length <= maxLength) return prompt;
  
  return prompt.substring(0, maxLength) + '...';
}

/**
 * 提取提示词中的关键标签
 * @param {string} prompt - 提示词
 * @param {number} count - 提取数量
 * @returns {Array} 关键标签列表
 */
export function extractKeyTags(prompt, count = 5) {
  if (!prompt) return [];
  
  const tags = prompt.split(',').map(t => t.trim()).filter(t => t);
  
  // 简单的启发式：较长的标签通常更具体
  // 先返回前几个，后续可以基于权重优化
  return tags.slice(0, count);
}
