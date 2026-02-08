<script setup>
import { ref, computed, onMounted, watch } from 'vue';
import { globalState } from '../utils/globalVar';
import { mergePrompts, copyToClipboard } from '../utils/promptMerger.js';
import CostumeEditor from './CostumeEditor.vue';
import '@/assets/styles/LoraDetail.css';

const props = defineProps({
  lora: { type: Object, required: false, default: () => ({}) },
  show: { type: Boolean, default: false },
  currentPath: { type: String, required: true }
});

const emit = defineEmits(['close']);

// Tab management
const activeTab = ref('costumes'); // 'info', 'config', 'costumes'
const tabs = [
  { id: 'costumes', label: '👗 服装', count: 0 },
  { id: 'config', label: '⚙️ 配置' },
  { id: 'info', label: '📋 信息' }
];

// Preview gallery
const currentPreviewIndex = ref(0);
const previews = ref([]);

// Costume display
const selectedCostumeIndex = ref(0);
const showCopiedToast = ref(false);
const copiedType = ref('');

// Config editing
const isEditing = ref(false);
const editedConfig = ref(null);
const baseModels = ref([]);
const selectedBaseModel = ref('');
const showCostumeEditor = ref(false);

// Computed
const costumes = computed(() => props.lora?.costumes || []);
const selectedCostume = computed(() => costumes.value[selectedCostumeIndex.value]);
const costumePreviews = computed(() => selectedCostume.value?.previews || []);
const currentCostumePreview = computed(() => {
  if (costumePreviews.value.length === 0) return null;
  return costumePreviews.value[currentPreviewIndex.value];
});

// Update tab counts
watch(costumes, (newVal) => {
  const costumesTab = tabs.find(t => t.id === 'costumes');
  if (costumesTab) costumesTab.count = newVal.length;
}, { immediate: true });

// Methods
function handleOverlayClick(e) {
  if (e.target.classList.contains('overlay')) emit('close');
}

function nextPreview() {
  if (currentPreviewIndex.value < previews.value.length - 1) currentPreviewIndex.value++;
}

function prevPreview() {
  if (currentPreviewIndex.value > 0) currentPreviewIndex.value--;
}

function selectCostume(index) {
  selectedCostumeIndex.value = index;
  currentPreviewIndex.value = 0;
}

function nextCostumePreview() {
  if (currentPreviewIndex.value < costumePreviews.value.length - 1) currentPreviewIndex.value++;
}

function prevCostumePreview() {
  if (currentPreviewIndex.value > 0) currentPreviewIndex.value--;
}

async function copyCostumePrompt() {
  if (!selectedCostume.value) return;
  const success = await copyToClipboard(selectedCostume.value.prompt);
  if (success) {
    copiedType.value = '服装提示词';
    showToast();
  }
}

async function copyFullPrompt() {
  if (!selectedCostume.value) return;
  const activationText = props.lora?.config?.activation_text || '';
  const merged = mergePrompts(activationText, selectedCostume.value.prompt);
  const success = await copyToClipboard(merged);
  if (success) {
    copiedType.value = '完整提示词';
    showToast();
  }
}

function showToast() {
  showCopiedToast.value = true;
  setTimeout(() => showCopiedToast.value = false, 2000);
}

async function loadBaseModels() {
  try {
    const response = await fetch('http://localhost:5000/base-models');
    if (response.ok) baseModels.value = await response.json();
  } catch (error) {
    console.error('Error loading base models:', error);
  }
}

function startEditing() {
  editedConfig.value = {
    activation_text: props.lora?.config?.activation_text || '',
    preferred_weight: props.lora?.config?.preferred_weight || 0,
    notes: props.lora?.config?.notes || '',
    description: props.lora?.config?.description || '',
    base_model: props.lora?.config?.base_model || props.lora?.metadata?.base_model || '',
    civitai_link: props.lora?.config?.civitai_link || ''
  };
  selectedBaseModel.value = editedConfig.value.base_model;
  isEditing.value = true;
}

async function saveConfig() {
  try {
    const configToSave = { ...editedConfig.value, base_model: selectedBaseModel.value };
    const response = await fetch('http://localhost:5000/update-config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        path: props.currentPath,
        lora_name: props.lora?.base_name,
        config: configToSave
      })
    });

    if (!response.ok) throw new Error('保存失败');
    
    props.lora.config = configToSave;
    props.lora.has_config = true;
    if (props.lora.metadata) props.lora.metadata.base_model = selectedBaseModel.value;
    isEditing.value = false;
    alert('配置保存成功！');
  } catch (error) {
    console.error('保存配置失败:', error);
    alert(error.message || '保存失败');
  }
}

function handleImageClick(imageUrl) {
  globalState.openImageDetail(imageUrl);
}

async function handleSaveCostumes(costumes) {
  try {
    // Update the lora object directly for immediate UI update
    props.lora.costumes = costumes;
    
    // Also update config if it exists
    if (!props.lora.config) {
      props.lora.config = {};
    }
    props.lora.config.costumes = costumes;
    
    // Save to backend
    const response = await fetch('http://localhost:5000/update-config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        path: props.currentPath,
        lora_name: props.lora?.base_name,
        config: props.lora.config
      })
    });

    if (!response.ok) throw new Error('保存失败');
    
    showCostumeEditor.value = false;
    alert('服装配置保存成功！');
  } catch (error) {
    console.error('保存服装配置失败:', error);
    alert(error.message || '保存失败');
  }
}

function resetState() {
  currentPreviewIndex.value = 0;
  selectedCostumeIndex.value = 0;
  previews.value = [];
  if (props.lora?.has_preview) previews.value = [props.lora.preview_path];
}

// Watch for lora changes
watch(() => props.lora, async (newLora) => {
  if (!newLora) return;
  resetState();
  if (newLora.has_preview) {
    // Load all previews
    try {
      const params = new URLSearchParams({ name: newLora.base_name, path: props.currentPath }).toString();
      const response = await fetch(`http://localhost:5000/previews?${params}`);
      const data = await response.json();
      if (data.previews?.length > 0) {
        const mainPreview = newLora.preview_path;
        const otherPreviews = data.previews.filter(p => p !== mainPreview);
        previews.value = [mainPreview, ...otherPreviews];
      }
    } catch (error) {
      console.error('获取预览图列表失败:', error);
    }
  }
}, { deep: true });

onMounted(() => {
  if (!props.lora) return;
  resetState();
  loadBaseModels();
});
</script>

<template>
  <Transition name="fade">
    <div v-if="show && lora" class="overlay" @click="handleOverlayClick">
      <div class="detail-card">
        <button class="close-btn" @click="emit('close')">×</button>
        
        <div class="detail-layout">
          <!-- Left: Preview Gallery -->
          <div class="preview-column">
            <div class="main-preview">
              <div v-if="previews.length > 0" class="image-wrapper" @click="handleImageClick(`http://localhost:5000${previews[currentPreviewIndex]}`)">
                <img :src="`http://localhost:5000${previews[currentPreviewIndex]}`" :alt="lora.name" class="preview-image" />
                <div class="image-overlay">
                  <span>🔍 查看大图</span>
                </div>
              </div>
              <div v-else class="no-preview">
                <span class="icon">🖼️</span>
                <span>无预览图</span>
              </div>
            </div>
            
            <!-- Preview Navigation -->
            <div v-if="previews.length > 1" class="preview-nav">
              <button class="nav-btn" @click="prevPreview" :disabled="currentPreviewIndex === 0">◀</button>
              <div class="preview-indicators">
                <span
                  v-for="(_, idx) in previews"
                  :key="idx"
                  class="indicator"
                  :class="{ active: currentPreviewIndex === idx }"
                  @click="currentPreviewIndex = idx"
                ></span>
              </div>
              <button class="nav-btn" @click="nextPreview" :disabled="currentPreviewIndex === previews.length - 1">▶</button>
            </div>
          </div>
          
          <!-- Right: Content Area -->
          <div class="content-column">
            <!-- Header -->
            <div class="content-header">
              <h1 class="lora-title">{{ lora.name.replace('.safetensors', '') }}</h1>
              <div class="meta-badges">
                <span class="badge model">{{ lora.metadata?.base_model || 'Unknown' }}</span>
                <span class="badge version">SD {{ lora.metadata?.ss_base_model_version || '?' }}</span>
                <span v-if="costumes.length > 0" class="badge costumes">👗 {{ costumes.length }}套服装</span>
              </div>
            </div>
            
            <!-- Tabs -->
            <div class="tabs-container">
              <div class="tabs">
                <button
                  v-for="tab in tabs"
                  :key="tab.id"
                  class="tab-btn"
                  :class="{ active: activeTab === tab.id }"
                  @click="activeTab = tab.id"
                >
                  {{ tab.label }}
                  <span v-if="tab.count" class="tab-count">{{ tab.count }}</span>
                </button>
              </div>
              
              <!-- Tab Content -->
              <div class="tab-content">
                <!-- Costumes Tab -->
                <div v-if="activeTab === 'costumes'" class="costumes-panel">
                  <div v-if="costumes.length > 0" class="costumes-layout">
                    <!-- Costume Selector -->
                    <div class="costume-list">
                      <button
                        v-for="(costume, idx) in costumes"
                        :key="idx"
                        class="costume-item"
                        :class="{ active: selectedCostumeIndex === idx }"
                        @click="selectCostume(idx)"
                      >
                        <span class="costume-number">{{ idx + 1 }}</span>
                        <span class="costume-name">{{ costume.name }}</span>
                      </button>
                    </div>
                    
                    <!-- Selected Costume Detail -->
                    <div v-if="selectedCostume" class="costume-detail">
                      <h3 class="detail-title">{{ selectedCostume.name }}</h3>
                      
                      <!-- Costume Preview -->
                      <div class="costume-preview" v-if="costumePreviews.length > 0">
                        <div class="preview-frame">
                          <img :src="`http://localhost:5000${currentCostumePreview}`" :alt="selectedCostume.name" />
                        </div>
                        <div v-if="costumePreviews.length > 1" class="costume-preview-nav">
                          <button @click="prevCostumePreview" :disabled="currentPreviewIndex === 0">◀</button>
                          <span>{{ currentPreviewIndex + 1 }} / {{ costumePreviews.length }}</span>
                          <button @click="nextCostumePreview" :disabled="currentPreviewIndex === costumePreviews.length - 1">▶</button>
                        </div>
                      </div>
                      
                      <!-- Prompt Display -->
                      <div class="prompt-section">
                        <label>服装提示词</label>
                        <div class="prompt-box">
                          <pre>{{ selectedCostume.prompt }}</pre>
                        </div>
                      </div>
                      
                       <!-- Action Buttons -->
                       <div class="action-buttons">
                         <button class="btn-secondary" @click="copyCostumePrompt">
                           <span>📋</span> 复制服装提示词
                         </button>
                         <button class="btn-primary" @click="copyFullPrompt">
                           <span>📋</span> 复制完整提示词
                         </button>
                       </div>
                       
                       <!-- Manage Button -->
                       <div class="manage-section">
                         <button class="btn-text" @click="showCostumeEditor = true">
                           ⚙️ 管理服装和预览图
                         </button>
                       </div>
                     </div>
                   </div>
                  
                   <!-- Empty State -->
                   <div v-else class="empty-costumes">
                     <div class="empty-icon">👗</div>
                     <h3>暂无服装配置</h3>
                     <p>为这个角色添加不同服装的提示词，方便后续使用</p>
                     <button class="btn-primary" @click="showCostumeEditor = true">
                      在配置中添加
                    </button>
                  </div>
                </div>
                
                <!-- Config Tab -->
                <div v-if="activeTab === 'config'" class="config-panel">
                  <div class="panel-header">
                    <h3>配置信息</h3>
                    <button v-if="!isEditing" class="btn-text" @click="startEditing">编辑</button>
                    <button v-else class="btn-primary" @click="saveConfig">保存</button>
                  </div>
                  
                  <div v-if="isEditing" class="edit-form">
                    <div class="form-group">
                      <label>触发词</label>
                      <textarea v-model="editedConfig.activation_text" rows="3"></textarea>
                    </div>
                    <div class="form-row">
                      <div class="form-group">
                        <label>推荐权重</label>
                        <input type="number" v-model.number="editedConfig.preferred_weight" step="0.1" />
                      </div>
                      <div class="form-group">
                        <label>基础模型</label>
                        <select v-model="selectedBaseModel">
                          <option value="">-- 选择 --</option>
                          <option v-for="model in baseModels" :key="model" :value="model">{{ model }}</option>
                        </select>
                      </div>
                    </div>
                    <div class="form-group">
                      <label>备注 / 服装配置</label>
                      <textarea v-model="editedConfig.notes" rows="6" placeholder="每套服装一行：服装名: 提示词"></textarea>
                    </div>
                    <div class="form-group">
                      <label>Civitai 链接</label>
                      <input type="text" v-model="editedConfig.civitai_link" />
                    </div>
                  </div>
                  
                  <div v-else class="view-form">
                    <div class="info-row">
                      <span class="label">触发词</span>
                      <span class="value">{{ lora.config?.activation_text || '未设置' }}</span>
                    </div>
                    <div class="info-row">
                      <span class="label">推荐权重</span>
                      <span class="value">{{ lora.config?.preferred_weight || '未设置' }}</span>
                    </div>
                    <div class="info-row">
                      <span class="label">基础模型</span>
                      <span class="value">{{ lora.config?.base_model || lora.metadata?.base_model || 'Unknown' }}</span>
                    </div>
                    <div v-if="lora.config?.civitai_link" class="info-row">
                      <span class="label">Civitai</span>
                      <a :href="lora.config.civitai_link" target="_blank" class="link">访问页面 →</a>
                    </div>
                  </div>
                </div>
                
                <!-- Info Tab -->
                <div v-if="activeTab === 'info'" class="info-panel">
                  <div class="metadata-grid">
                    <div class="meta-card">
                      <span class="meta-label">适用版本</span>
                      <span class="meta-value">{{ lora.metadata?.ss_base_model_version || 'Unknown' }}</span>
                    </div>
                    <div class="meta-card">
                      <span class="meta-label">Module</span>
                      <span class="meta-value">{{ lora.metadata?.ss_network_module || 'N/A' }}</span>
                    </div>
                    <div class="meta-card">
                      <span class="meta-label">Dim</span>
                      <span class="meta-value">{{ lora.metadata?.ss_network_dim || 'N/A' }}</span>
                    </div>
                    <div class="meta-card">
                      <span class="meta-label">Alpha</span>
                      <span class="meta-value">{{ lora.metadata?.ss_network_alpha || 'N/A' }}</span>
                    </div>
                  </div>
                </div>
              </div>
            </div>
          </div>
        </div>
        
         <!-- Toast -->
         <div class="toast" :class="{ show: showCopiedToast }">
           ✓ {{ copiedType }}已复制
         </div>
         
         <!-- Costume Editor Modal -->
         <CostumeEditor
           v-if="showCostumeEditor"
           :lora="lora"
           :current-path="currentPath"
           @save="handleSaveCostumes"
           @cancel="showCostumeEditor = false"
         />
       </div>
     </div>
   </Transition>
 </template>

<style scoped>
/* ===== Overlay & Card ===== */
.overlay {
  position: fixed;
  inset: 0;
  background: rgba(45, 52, 54, 0.7);
  backdrop-filter: blur(12px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 1000;
  padding: var(--space-6);
}

.detail-card {
  background: var(--bg-secondary);
  border-radius: var(--radius-xl);
  width: 100%;
  max-width: 1200px;
  max-height: 90vh;
  overflow: hidden;
  position: relative;
  box-shadow: var(--shadow-lg);
  border: 1px solid var(--border-light);
  animation: slideUp 0.4s var(--ease-spring);
}

@keyframes slideUp {
  from { opacity: 0; transform: translateY(30px); }
  to { opacity: 1; transform: translateY(0); }
}

.close-btn {
  position: absolute;
  top: var(--space-4);
  right: var(--space-4);
  width: 40px;
  height: 40px;
  border-radius: var(--radius-full);
  background: var(--bg-tertiary);
  border: 1px solid var(--border-light);
  font-size: var(--text-xl);
  cursor: pointer;
  z-index: 10;
  transition: all var(--duration-fast);
}

.close-btn:hover {
  background: var(--accent-primary);
  color: var(--text-inverse);
  transform: rotate(90deg);
}

/* ===== Layout ===== */
.detail-layout {
  display: grid;
  grid-template-columns: 420px 1fr;
  height: 90vh;
}

@media (max-width: 900px) {
  .detail-layout {
    grid-template-columns: 1fr;
    grid-template-rows: auto 1fr;
  }
}

/* ===== Left Column: Preview ===== */
.preview-column {
  background: linear-gradient(135deg, var(--bg-tertiary), var(--bg-hover));
  padding: var(--space-6);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  border-right: 1px solid var(--border-light);
}

.main-preview {
  flex: 1;
  display: flex;
  align-items: center;
  justify-content: center;
}

.image-wrapper {
  position: relative;
  width: 100%;
  aspect-ratio: 1;
  border-radius: var(--radius-lg);
  overflow: hidden;
  background: var(--bg-secondary);
  box-shadow: var(--shadow-md);
  cursor: zoom-in;
}

.preview-image {
  width: 100%;
  height: 100%;
  object-fit: cover;
  transition: transform 0.5s var(--ease-default);
}

.image-wrapper:hover .preview-image {
  transform: scale(1.05);
}

.image-overlay {
  position: absolute;
  inset: 0;
  background: rgba(0, 0, 0, 0.4);
  display: flex;
  align-items: center;
  justify-content: center;
  opacity: 0;
  transition: opacity var(--duration-fast);
}

.image-overlay span {
  color: white;
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  padding: var(--space-2) var(--space-4);
  background: rgba(255, 255, 255, 0.2);
  border-radius: var(--radius-full);
  backdrop-filter: blur(4px);
}

.image-wrapper:hover .image-overlay {
  opacity: 1;
}

.no-preview {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-3);
  color: var(--text-muted);
}

.no-preview .icon {
  font-size: var(--text-4xl);
  opacity: 0.5;
}

.preview-nav {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
}

.nav-btn {
  width: 36px;
  height: 36px;
  border-radius: var(--radius-md);
  background: var(--bg-secondary);
  border: 1px solid var(--border-light);
  cursor: pointer;
  transition: all var(--duration-fast);
}

.nav-btn:hover:not(:disabled) {
  background: var(--accent-primary);
  color: var(--text-inverse);
  border-color: var(--accent-primary);
}

.nav-btn:disabled {
  opacity: 0.3;
  cursor: not-allowed;
}

.preview-indicators {
  display: flex;
  gap: var(--space-2);
}

.indicator {
  width: 8px;
  height: 8px;
  border-radius: var(--radius-full);
  background: var(--border-medium);
  cursor: pointer;
  transition: all var(--duration-fast);
}

.indicator.active {
  background: var(--accent-primary);
  width: 24px;
}

/* ===== Right Column: Content ===== */
.content-column {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.content-header {
  padding: var(--space-6) var(--space-6) var(--space-4);
  border-bottom: 1px solid var(--divider);
}

.lora-title {
  font-family: var(--font-display);
  font-size: var(--text-2xl);
  font-weight: var(--font-normal);
  color: var(--text-primary);
  margin: 0 0 var(--space-3) 0;
  line-height: 1.2;
}

.meta-badges {
  display: flex;
  gap: var(--space-2);
  flex-wrap: wrap;
}

.badge {
  display: inline-flex;
  align-items: center;
  padding: var(--space-1) var(--space-3);
  border-radius: var(--radius-full);
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
}

.badge.model {
  background: var(--accent-light);
  color: var(--accent-primary);
}

.badge.version {
  background: var(--bg-tertiary);
  color: var(--text-secondary);
}

.badge.costumes {
  background: linear-gradient(135deg, var(--accent-primary), var(--accent-secondary));
  color: var(--text-inverse);
}

/* ===== Tabs ===== */
.tabs-container {
  flex: 1;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.tabs {
  display: flex;
  padding: 0 var(--space-6);
  border-bottom: 1px solid var(--divider);
  gap: var(--space-1);
}

.tab-btn {
  position: relative;
  padding: var(--space-3) var(--space-5);
  background: none;
  border: none;
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  color: var(--text-secondary);
  cursor: pointer;
  transition: all var(--duration-fast);
}

.tab-btn:hover {
  color: var(--text-primary);
}

.tab-btn.active {
  color: var(--accent-primary);
}

.tab-btn.active::after {
  content: '';
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  height: 2px;
  background: var(--accent-primary);
  border-radius: 2px 2px 0 0;
}

.tab-count {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  min-width: 18px;
  height: 18px;
  padding: 0 5px;
  margin-left: var(--space-1);
  background: var(--accent-primary);
  color: var(--text-inverse);
  border-radius: var(--radius-full);
  font-size: 10px;
}

.tab-content {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-5) var(--space-6);
}

/* ===== Costumes Panel ===== */
.costumes-layout {
  display: grid;
  grid-template-columns: 200px 1fr;
  gap: var(--space-5);
  height: 100%;
}

.costume-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.costume-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3) var(--space-4);
  background: var(--bg-tertiary);
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: all var(--duration-fast);
  text-align: left;
}

.costume-item:hover {
  background: var(--bg-hover);
  border-color: var(--border-light);
}

.costume-item.active {
  background: var(--accent-primary);
  border-color: var(--accent-primary);
  color: var(--text-inverse);
}

.costume-number {
  width: 24px;
  height: 24px;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(255, 255, 255, 0.2);
  border-radius: var(--radius-full);
  font-size: var(--text-xs);
  font-weight: var(--font-bold);
}

.costume-name {
  flex: 1;
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

/* Costume Detail */
.costume-detail {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.detail-title {
  font-family: var(--font-display);
  font-size: var(--text-xl);
  font-weight: var(--font-normal);
  margin: 0;
  color: var(--text-primary);
}

.costume-preview {
  background: var(--bg-tertiary);
  border-radius: var(--radius-lg);
  padding: var(--space-3);
}

.preview-frame {
  aspect-ratio: 1;
  border-radius: var(--radius-md);
  overflow: hidden;
  background: var(--bg-secondary);
}

.preview-frame img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.costume-preview-nav {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  margin-top: var(--space-2);
  font-size: var(--text-sm);
  color: var(--text-secondary);
}

.costume-preview-nav button {
  padding: var(--space-1) var(--space-2);
  background: var(--bg-secondary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
  cursor: pointer;
}

.prompt-section label {
  display: block;
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.5px;
  margin-bottom: var(--space-2);
}

.prompt-box {
  background: var(--bg-tertiary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  max-height: 150px;
  overflow-y: auto;
}

.prompt-box pre {
  margin: 0;
  font-family: var(--font-mono);
  font-size: var(--text-sm);
  line-height: 1.6;
  color: var(--text-primary);
  white-space: pre-wrap;
  word-break: break-word;
}

.action-buttons {
  display: flex;
  gap: var(--space-3);
  margin-top: auto;
}

.manage-section {
  margin-top: var(--space-4);
  padding-top: var(--space-4);
  border-top: 1px solid var(--divider);
  display: flex;
  justify-content: center;
}

/* ===== Buttons ===== */
.btn-primary, .btn-secondary, .btn-text {
  display: inline-flex;
  align-items: center;
  gap: var(--space-2);
  padding: var(--space-3) var(--space-5);
  border-radius: var(--radius-md);
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  cursor: pointer;
  transition: all var(--duration-fast);
}

.btn-primary {
  background: var(--accent-primary);
  color: var(--text-inverse);
  border: none;
}

.btn-primary:hover {
  background: var(--accent-hover);
  transform: translateY(-1px);
  box-shadow: var(--shadow-sm);
}

.btn-secondary {
  background: var(--bg-tertiary);
  color: var(--text-primary);
  border: 1px solid var(--border-light);
}

.btn-secondary:hover {
  background: var(--bg-hover);
  border-color: var(--border-medium);
}

.btn-text {
  background: none;
  color: var(--accent-primary);
  border: none;
  padding: var(--space-2) var(--space-3);
}

.btn-text:hover {
  background: var(--accent-light);
}

/* ===== Config Panel ===== */
.panel-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--space-5);
}

.panel-header h3 {
  font-family: var(--font-display);
  font-size: var(--text-lg);
  font-weight: var(--font-normal);
  margin: 0;
}

.edit-form, .view-form {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
}

.form-row {
  display: grid;
  grid-template-columns: 1fr 1fr;
  gap: var(--space-4);
}

.form-group {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.form-group label {
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.form-group input,
.form-group textarea,
.form-group select {
  padding: var(--space-3);
  background: var(--bg-tertiary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  font-size: var(--text-sm);
  color: var(--text-primary);
}

.form-group input:focus,
.form-group textarea:focus,
.form-group select:focus {
  outline: none;
  border-color: var(--accent-primary);
  box-shadow: 0 0 0 3px var(--accent-light);
}

.info-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--space-3) 0;
  border-bottom: 1px solid var(--divider);
}

.info-row .label {
  font-size: var(--text-sm);
  color: var(--text-muted);
}

.info-row .value {
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  color: var(--text-primary);
}

.link {
  color: var(--accent-primary);
  text-decoration: none;
}

.link:hover {
  text-decoration: underline;
}

/* ===== Info Panel ===== */
.metadata-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: var(--space-4);
}

.meta-card {
  background: var(--bg-tertiary);
  border-radius: var(--radius-md);
  padding: var(--space-4);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.meta-label {
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  color: var(--text-muted);
  text-transform: uppercase;
}

.meta-value {
  font-size: var(--text-lg);
  font-weight: var(--font-medium);
  color: var(--text-primary);
}

/* ===== Empty State ===== */
.empty-costumes {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--space-10);
  text-align: center;
  color: var(--text-muted);
}

.empty-icon {
  font-size: var(--text-5xl);
  margin-bottom: var(--space-4);
}

.empty-costumes h3 {
  font-family: var(--font-display);
  font-size: var(--text-xl);
  font-weight: var(--font-normal);
  color: var(--text-primary);
  margin: 0 0 var(--space-2) 0;
}

.empty-costumes p {
  font-size: var(--text-sm);
  margin: 0 0 var(--space-5) 0;
}

/* ===== Toast ===== */
.toast {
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
  opacity: 0;
  transition: all var(--duration-normal) var(--ease-spring);
  z-index: 1001;
}

.toast.show {
  transform: translateX(-50%) translateY(0);
  opacity: 1;
}

/* ===== Transitions ===== */
.fade-enter-active, .fade-leave-active {
  transition: opacity var(--duration-normal);
}

.fade-enter-from, .fade-leave-to {
  opacity: 0;
}
</style>
