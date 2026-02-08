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
const copiedType = ref('');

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
  if (success) {
    copiedType.value = '服装提示词';
    showCopyToast();
  }
}

async function copyFullPrompt() {
  if (!selectedCostume.value) return;
  const activationText = props.lora.config?.activation_text || '';
  const merged = mergePrompts(activationText, selectedCostume.value.prompt);
  const success = await copyToClipboard(merged);
  if (success) {
    copiedType.value = '完整提示词';
    showCopyToast();
  }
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
      ✓ {{ copiedType }}已复制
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
  margin: 0;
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
  margin: 0 0 var(--space-3) 0;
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
