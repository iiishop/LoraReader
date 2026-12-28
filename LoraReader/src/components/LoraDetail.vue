<script setup>
import { ref, computed, onMounted, watch } from 'vue';
import { globalState, initializeLoraCostumes } from '../utils/globalVar';
import { mergePrompts, copyToClipboard } from '../utils/promptMerger.js';
import { parseNotesToCostumes, createDefaultCostume, isCharacterLora } from '../utils/costumeParser.js';
import CostumeEditor from './CostumeEditor.vue';
import '@/assets/styles/LoraDetail.css';

const props = defineProps({
  lora: { type: Object, required: false, default: () => ({}) },
  show: { type: Boolean, default: false },
  currentPath: { type: String, required: true }
});

const emit = defineEmits(['close']);

// Tab management - default to 'config' if no costumes
const activeTab = computed(() => {
  if (!props.lora?.costumes || props.lora.costumes.length === 0) {
    return localActiveTab.value === 'costumes' ? 'config' : localActiveTab.value;
  }
  return localActiveTab.value;
});
const localActiveTab = ref('costumes');
const tabs = [
  { id: 'costumes', label: '服装' },
  { id: 'config', label: '配置' },
  { id: 'info', label: '信息' }
];

// All previews (left side - fixed)
const allPreviews = ref([]);
const currentPreviewIndex = ref(0);
const isDragging = ref(false);
const uploadInputRef = ref(null);

// Costume display (right side)
const selectedCostumeIndex = ref(0);
const showCopiedToast = ref(false);
const copiedText = ref('');
const showCostumeEditor = ref(false);

// Config editing
const isEditing = ref(false);
const editedConfig = ref(null);
const baseModels = ref([]);
const selectedBaseModel = ref('');

// Computed
const costumes = computed(() => {
  const result = props.lora?.costumes || [];
  console.log('[LoraDetail] Computing costumes for', props.lora?.name, ':', result.length);
  return result;
});
const hasCostumes = computed(() => costumes.value.length > 0);
const selectedCostume = computed(() => costumes.value[selectedCostumeIndex.value]);

// Get previews for current costume (or all if no costume selected)
const costumePreviews = computed(() => {
  if (!selectedCostume.value) return allPreviews.value;
  const assigned = selectedCostume.value.previews || [];
  // If no previews assigned to this costume, show all
  return assigned.length > 0 ? assigned : allPreviews.value;
});

const currentCostumePreviewIndex = ref(0);
const currentCostumePreview = computed(() => {
  const previews = costumePreviews.value;
  if (previews.length === 0) return null;
  return previews[currentCostumePreviewIndex.value];
});

// Load all available previews for this LoRA
async function loadAllPreviews() {
  if (!props.lora?.base_name) return;
  
  try {
    // Get base name without extension
    const baseName = props.lora.base_name.replace('.safetensors', '');
    
    // Try to load previews from backend
    const params = new URLSearchParams({
      name: props.lora.base_name,
      path: props.currentPath
    }).toString();
    
    const response = await fetch(`http://localhost:5000/previews?${params}`);
    const data = await response.json();
    
    if (data.previews?.length > 0) {
      allPreviews.value = data.previews;
    } else {
      // Fallback: construct preview paths based on naming convention
      // Main preview: A.png, Others: A_1.png, A_2.png...
      const previews = [];
      
      // Add main preview
      if (props.lora.preview_path) {
        previews.push(props.lora.preview_path);
      } else {
        previews.push(`/previews/${baseName}.png`);
      }
      
      // Try to find additional previews (A_1.png, A_2.png, etc.)
      // This is a client-side guess, backend should provide actual list
      for (let i = 1; i <= 10; i++) {
        previews.push(`/previews/${baseName}_${i}.png`);
      }
      
      allPreviews.value = previews;
    }
  } catch (error) {
    console.error('加载预览图失败:', error);
    // Fallback to main preview only
    if (props.lora?.preview_path) {
      allPreviews.value = [props.lora.preview_path];
    }
  }
}

// Navigation for all previews
function nextPreview() {
  if (currentPreviewIndex.value < allPreviews.value.length - 1) {
    currentPreviewIndex.value++;
  }
}

function prevPreview() {
  if (currentPreviewIndex.value > 0) {
    currentPreviewIndex.value--;
  }
}

// Navigation for costume previews
function nextCostumePreview() {
  if (currentCostumePreviewIndex.value < costumePreviews.value.length - 1) {
    currentCostumePreviewIndex.value++;
  }
}

function prevCostumePreview() {
  if (currentCostumePreviewIndex.value > 0) {
    currentCostumePreviewIndex.value--;
  }
}

// Select costume
function selectCostume(index) {
  selectedCostumeIndex.value = index;
  currentCostumePreviewIndex.value = 0;
}

// Copy functions
async function copyActivationText() {
  const text = props.lora?.config?.activation_text;
  if (!text) return;
  const success = await copyToClipboard(text);
  if (success) showToast('触发词已复制');
}

async function copyCostumePrompt() {
  if (!selectedCostume.value) return;
  const success = await copyToClipboard(selectedCostume.value.prompt);
  if (success) showToast('服装提示词已复制');
}

async function copyFullPrompt() {
  if (!selectedCostume.value) return;
  const activationText = props.lora?.config?.activation_text || '';
  const merged = mergePrompts(activationText, selectedCostume.value.prompt);
  const success = await copyToClipboard(merged);
  if (success) showToast('完整提示词已复制');
}

function showToast(text) {
  copiedText.value = text;
  showCopiedToast.value = true;
  setTimeout(() => showCopiedToast.value = false, 2000);
}

// Image click to enlarge
function handleImageClick(imageUrl) {
  globalState.openImageDetail(imageUrl);
}

// Drag and drop upload
function handleDragOver(e) {
  e.preventDefault();
  isDragging.value = true;
}

function handleDragLeave(e) {
  e.preventDefault();
  isDragging.value = false;
}

async function handleDrop(e) {
  e.preventDefault();
  isDragging.value = false;
  
  const files = e.dataTransfer.files;
  if (files.length === 0) return;
  
  await uploadPreview(files[0]);
}

async function uploadPreview(file) {
  if (!file.type.startsWith('image/')) {
    alert('请上传图片文件');
    return;
  }

  const formData = new FormData();
  formData.append('file', file);
  formData.append('lora_name', props.lora?.base_name);
  formData.append('path', props.currentPath);

  try {
    const response = await fetch('http://localhost:5000/upload-preview', {
      method: 'POST',
      body: formData
    });

    if (response.ok) {
      const data = await response.json();
      // Build preview path from filename: /preview?path=...&file=...
      const previewPath = `/preview?path=${encodeURIComponent(props.currentPath)}&file=${encodeURIComponent(data.filename)}`;
      allPreviews.value.push(previewPath);
      showToast('预览图上传成功');
    }
  } catch (error) {
    console.error('上传失败:', error);
    alert('上传预览图失败');
  }
}

// Trigger file input click
function triggerUpload() {
  uploadInputRef.value?.click();
}

// Handle file input change
function handleFileSelect(event) {
  const file = event.target.files?.[0];
  if (file) {
    uploadPreview(file);
    event.target.value = ''; // Reset input
  }
}

// Assign preview to costume
async function assignPreviewToCostume(previewPath, costumeIndex) {
  if (!props.lora?.costumes?.[costumeIndex]) {
    alert('服装不存在');
    return;
  }
  
  const costume = props.lora.costumes[costumeIndex];
  if (!costume.previews) {
    costume.previews = [];
  }
  
  // Add if not already assigned
  if (!costume.previews.includes(previewPath)) {
    costume.previews.push(previewPath);
    
    // Save to backend
    try {
      if (!props.lora.config) props.lora.config = {};
      
      const updatedConfig = {
        ...props.lora.config,
        costumes: props.lora.costumes
      };
      
      const response = await fetch('http://localhost:5000/update-config', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          path: props.currentPath,
          lora_name: props.lora?.base_name,
          config: updatedConfig
        })
      });
      
      if (response.ok) {
        // 强制更新UI
        props.lora.config = JSON.parse(JSON.stringify(updatedConfig));
        props.lora.costumes = JSON.parse(JSON.stringify(props.lora.costumes));
        showToast(`已添加到 ${costume.name}`);
      }
    } catch (error) {
      console.error('保存失败:', error);
      alert('保存失败');
    }
  } else {
    showToast(`已在 ${costume.name} 中`);
  }
}

// Set main preview - uses swap-preview endpoint with index
async function setMainPreview(previewIndex) {
  try {
    const response = await fetch('http://localhost:5000/swap-preview', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        path: props.currentPath,
        lora_name: props.lora?.base_name,
        preview_index: previewIndex
      })
    });

    if (response.ok) {
      // Swap in local array: move selected to first position
      if (previewIndex > 0 && previewIndex < allPreviews.value.length) {
        const [preview] = allPreviews.value.splice(previewIndex, 1);
        allPreviews.value.unshift(preview);
        currentPreviewIndex.value = 0;
      }
      showToast('已设为主预览图');
    }
  } catch (error) {
    console.error('设置主预览图失败:', error);
  }
}

// Config editing
async function loadBaseModels() {
  try {
    const response = await fetch('http://localhost:5000/base-models');
    if (response.ok) baseModels.value = await response.json();
  } catch (error) {
    console.error('加载基础模型失败:', error);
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
    const configToSave = { 
      ...editedConfig.value, 
      base_model: selectedBaseModel.value,
      costumes: props.lora?.config?.costumes || [] // Preserve costumes
    };
    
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
    
    // 强制更新 - 使用深拷贝和重新赋值来确保响应性
    props.lora.config = JSON.parse(JSON.stringify(configToSave));
    props.lora.has_config = true;
    if (props.lora.metadata) {
      props.lora.metadata.base_model = selectedBaseModel.value;
    }
    
    // 重新初始化costumes（如果notes改变了，会从新的notes + existing costumes合并）
    console.log('[LoraDetail] Reinitializing costumes after config save');
    initializeLoraCostumes(props.lora);
    
    isEditing.value = false;
    showToast('配置保存成功');
  } catch (error) {
    console.error('保存配置失败:', error);
    alert(error.message || '保存失败');
  }
}

// Auto-extract costumes from notes and save
async function autoExtractAndSaveCostumes() {
  console.log('[LoraDetail] autoExtractAndSaveCostumes called for:', props.lora?.name);
  
  try {
    // Check if it's a character LoRA and has notes
    if (!isCharacterLora(props.lora)) {
      console.log('[LoraDetail] Not a character LoRA, skipping extraction');
      return;
    }
    
    const notes = props.lora?.config?.notes;
    if (!notes) {
      console.log('[LoraDetail] No notes found, skipping extraction');
      return;
    }
    
    // Build costume list
    const costumes = [];
    
    // 1. Add default costume from activation text
    const defaultCostume = createDefaultCostume(props.lora.config?.activation_text);
    if (defaultCostume) {
      costumes.push(defaultCostume);
    }
    
    // 2. Parse notes for additional costumes
    const parsedCostumes = parseNotesToCostumes(notes);
    costumes.push(...parsedCostumes);
    
    // 3. Normalize prompts: if prompt is empty, use name as prompt
    const normalizedCostumes = costumes.map(c => {
      if (!c.prompt || !c.prompt.trim()) {
        return {
          ...c,
          prompt: c.name
        };
      }
      return c;
    });
    
    // 4. Filter out empty costumes
    const validCostumes = normalizedCostumes.filter(c => c.name.trim());
    
    console.log('[LoraDetail] Auto-extracted costumes:', validCostumes.length);
    console.log('[LoraDetail] Costume details:', validCostumes);
    
    // Save if we found costumes
    if (validCostumes.length > 0) {
      await handleSaveCostumes(validCostumes);
    }
  } catch (error) {
    console.error('[LoraDetail] Error in autoExtractAndSaveCostumes:', error);
  }
}

// Costume editor save
async function handleSaveCostumes(costumes) {
  console.log('[LoraDetail] handleSaveCostumes called with:', costumes);
  
  try {
    // 创建新的config对象以确保响应性
    if (!props.lora.config) props.lora.config = {};
    
    const updatedConfig = {
      ...props.lora.config,
      costumes: costumes
    };
    
    console.log('[LoraDetail] Sending to backend:', {
      path: props.currentPath,
      lora_name: props.lora?.base_name,
      config: updatedConfig
    });
    
    const response = await fetch('http://localhost:5000/update-config', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        path: props.currentPath,
        lora_name: props.lora?.base_name,
        config: updatedConfig
      })
    });

    if (!response.ok) throw new Error('保存失败');
    
    const responseData = await response.json();
    console.log('[LoraDetail] Backend response:', responseData);
    
    // 强制更新 - 使用深拷贝来确保响应性
    props.lora.config = JSON.parse(JSON.stringify(updatedConfig));
    props.lora.costumes = JSON.parse(JSON.stringify(costumes));
    
    showCostumeEditor.value = false;
    showToast('服装配置保存成功');
  } catch (error) {
    console.error('保存服装配置失败:', error);
    alert(error.message || '保存失败');
  }
}

// Close handler
function handleOverlayClick(e) {
  if (e.target.classList.contains('overlay')) emit('close');
}

// Reset state when lora changes
function resetState() {
  currentPreviewIndex.value = 0;
  currentCostumePreviewIndex.value = 0;
  selectedCostumeIndex.value = 0;
  loadAllPreviews();
}

// Reload config from backend to get latest data
async function reloadConfigFromBackend() {
  if (!props.lora?.base_name || !props.currentPath) return;
  
  try {
    console.log('[LoraDetail] Reloading config from backend for:', props.lora.name);
    const params = new URLSearchParams({
      path: props.currentPath,
      lora_name: props.lora.base_name
    });
    
    const response = await fetch(`http://localhost:5000/lora-config?${params}`);
    if (response.ok) {
      const data = await response.json();
      console.log('[LoraDetail] Received config from backend:', data);
      
      // Update lora.config with latest data
      props.lora.config = data.config;
      
      // Reinitialize costumes
      initializeLoraCostumes(props.lora);
      
      console.log('[LoraDetail] Config reloaded, costumes:', props.lora.costumes?.length);
    }
  } catch (error) {
    console.error('[LoraDetail] Error reloading config:', error);
  }
}

watch(() => props.lora, (newLora) => {
  if (newLora) resetState();
}, { deep: true });

watch(() => props.show, (isShow) => {
  if (isShow && props.lora) {
    resetState();
    loadBaseModels();
    // 重新加载config获取最新数据
    reloadConfigFromBackend();
  }
});

onMounted(() => {
  if (props.show && props.lora) {
    resetState();
    loadBaseModels();
    reloadConfigFromBackend();
  }
});
</script>

<template>
  <Transition name="fade">
    <div v-if="show && lora" class="overlay" @click="handleOverlayClick">
      <div class="detail-card">
        <button class="close-btn" @click="emit('close')">x</button>
        
        <div class="detail-layout">
          <!-- Left: All Previews (Fixed) -->
          <div class="preview-column">
            <div class="column-title">预览图</div>
            
            <div class="main-preview">
              <div 
                v-if="allPreviews.length > 0" 
                class="image-wrapper"
                :class="{ dragging: isDragging }"
                @click="handleImageClick(`http://localhost:5000${allPreviews[currentPreviewIndex]}`)"
                @dragover="handleDragOver"
                @dragleave="handleDragLeave"
                @drop="handleDrop"
              >
                <img 
                  :src="`http://localhost:5000${allPreviews[currentPreviewIndex]}`" 
                  :alt="lora.name"
                  @error="$event.target.style.display='none'"
                />
                <div class="image-overlay">
                  <span>查看大图</span>
                </div>
                <div v-if="isDragging" class="drag-overlay">
                  <span>释放以上传</span>
                </div>
              </div>
              <div v-else class="no-preview">
                <span>暂无预览图</span>
              </div>
            </div>
            
            <!-- Preview Navigation -->
            <div v-if="allPreviews.length > 1" class="preview-nav">
              <button class="nav-btn" @click="prevPreview" :disabled="currentPreviewIndex === 0">
                prev
              </button>
              <span class="nav-indicator">{{ currentPreviewIndex + 1 }} / {{ allPreviews.length }}</span>
              <button class="nav-btn" @click="nextPreview" :disabled="currentPreviewIndex === allPreviews.length - 1">
                next
              </button>
            </div>
            
            <!-- Thumbnail List -->
            <div v-if="allPreviews.length > 1" class="thumbnail-list">
              <div
                v-for="(preview, idx) in allPreviews"
                :key="idx"
                class="thumbnail"
                :class="{ active: currentPreviewIndex === idx, main: idx === 0 }"
                @click="currentPreviewIndex = idx"
              >
                <img :src="`http://localhost:5000${preview}`" @error="$event.target.style.display='none'" />
                <span v-if="idx === 0" class="main-badge">主</span>
                
                <!-- Assign to Costume Menu -->
                <div v-if="hasCostumes" class="thumbnail-menu" @click.stop>
                  <select 
                    class="costume-select" 
                    @change="assignPreviewToCostume(preview, parseInt($event.target.value)); $event.target.value = ''"
                  >
                    <option value="">发送到...</option>
                    <option 
                      v-for="(costume, cIdx) in costumes" 
                      :key="cIdx" 
                      :value="cIdx"
                    >
                      {{ costume.name }}
                    </option>
                  </select>
                </div>
              </div>
            </div>
            
            <!-- Upload Button -->
            <button class="btn-secondary full-width upload-btn" @click="triggerUpload">
              上传预览图
            </button>
            <input 
              ref="uploadInputRef" 
              type="file" 
              accept="image/*" 
              @change="handleFileSelect" 
              style="display: none;"
            />
            
            <!-- Set Main Button -->
            <button 
              v-if="allPreviews.length > 1 && currentPreviewIndex > 0" 
              class="btn-secondary full-width"
              @click="setMainPreview(currentPreviewIndex)"
            >
              设为主预览图
            </button>
          </div>
          
          <!-- Right: Content Area -->
          <div class="content-column">
            <!-- Header -->
            <div class="content-header">
              <h1 class="lora-title">{{ lora.name.replace('.safetensors', '') }}</h1>
              <div class="meta-badges">
                <span class="badge model">{{ lora.metadata?.base_model || 'Unknown' }}</span>
                <span class="badge version">SD {{ lora.metadata?.ss_base_model_version || '?' }}</span>
                <span v-if="hasCostumes" class="badge costumes">{{ costumes.length }}套服装</span>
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
                  @click="localActiveTab = tab.id"
                >
                  {{ tab.label }}
                </button>
              </div>
              
              <!-- Tab Content -->
              <div class="tab-content">
                <!-- Costumes Tab -->
                <div v-if="activeTab === 'costumes'" class="costumes-panel">
                  <div v-if="hasCostumes" class="costumes-layout">
                    <!-- Costume List -->
                    <div class="costume-list">
                      <div
                        v-for="(costume, idx) in costumes"
                        :key="idx"
                        class="costume-item"
                        :class="{ active: selectedCostumeIndex === idx }"
                        @click="selectCostume(idx)"
                      >
                        <div class="costume-thumb" v-if="costume.previews?.length">
                          <img :src="`http://localhost:5000${costume.previews[costume.main_preview_index || 0]}`" />
                        </div>
                        <div class="costume-thumb placeholder" v-else></div>
                        <div class="costume-info">
                          <span class="costume-name">{{ costume.name }}</span>
                          <span class="costume-count">{{ costume.previews?.length || 0 }}张预览</span>
                        </div>
                      </div>
                    </div>
                    
                    <!-- Selected Costume Detail -->
                    <div v-if="selectedCostume" class="costume-detail">
                      <h3 class="detail-title">{{ selectedCostume.name }}</h3>
                      
                      <!-- Costume Preview Gallery -->
                      <div class="costume-preview-section">
                        <div v-if="costumePreviews.length > 0" class="costume-preview-display">
                          <div class="preview-frame" @click="handleImageClick(`http://localhost:5000${currentCostumePreview}`)">
                            <img :src="`http://localhost:5000${currentCostumePreview}`" />
                          </div>
                          <div v-if="costumePreviews.length > 1" class="costume-preview-nav">
                            <button @click="prevCostumePreview" :disabled="currentCostumePreviewIndex === 0">prev</button>
                            <span>{{ currentCostumePreviewIndex + 1 }} / {{ costumePreviews.length }}</span>
                            <button @click="nextCostumePreview" :disabled="currentCostumePreviewIndex === costumePreviews.length - 1">next</button>
                          </div>
                        </div>
                        <div v-else class="no-costume-preview">
                          该服装未分配预览图
                        </div>
                      </div>
                      
                      <!-- Prompt Section -->
                      <div class="prompt-section">
                        <label>服装提示词</label>
                        <div class="prompt-box">
                          <pre>{{ selectedCostume.prompt }}</pre>
                        </div>
                      </div>
                      
                      <!-- Action Buttons -->
                      <div class="action-buttons">
                        <button class="btn-secondary" @click="copyCostumePrompt">复制服装提示词</button>
                        <button class="btn-primary" @click="copyFullPrompt">复制完整提示词</button>
                      </div>
                      
                      <!-- Manage Button -->
                      <div class="manage-section">
                        <button class="btn-text" @click="showCostumeEditor = true">管理服装和预览图</button>
                      </div>
                    </div>
                  </div>
                  
                  <!-- Empty State -->
                  <div v-else class="empty-costumes">
                    <div class="empty-title">暂无服装配置</div>
                    <p>为这个角色添加不同服装的提示词</p>
                    <button class="btn-primary" @click="showCostumeEditor = true">添加服装配置</button>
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
                      <div class="value-with-copy">
                        <span class="value">{{ lora.config?.activation_text || '未设置' }}</span>
                        <button v-if="lora.config?.activation_text" class="btn-text small" @click="copyActivationText">复制</button>
                      </div>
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
                      <a :href="lora.config.civitai_link" target="_blank" class="link">访问页面</a>
                    </div>
                    
                    <!-- Add Costumes Button if none -->
                    <div v-if="!hasCostumes" class="add-costume-prompt">
                      <p>检测到备注中可能包含服装信息</p>
                      <button class="btn-primary" @click="autoExtractAndSaveCostumes">提取为服装配置</button>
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
          {{ copiedText }}
        </div>
        
        <!-- Costume Editor Modal -->
        <CostumeEditor
          v-if="showCostumeEditor"
          :lora="lora"
          :current-path="currentPath"
          :all-previews="allPreviews"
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
  grid-template-columns: 360px 1fr;
  height: 90vh;
}

@media (max-width: 900px) {
  .detail-layout {
    grid-template-columns: 1fr;
    grid-template-rows: auto 1fr;
  }
}

/* ===== Left Column: All Previews ===== */
.preview-column {
  background: var(--bg-tertiary);
  padding: var(--space-5);
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  border-right: 1px solid var(--border-light);
  overflow-y: auto;
}

.column-title {
  font-family: var(--font-display);
  font-size: var(--text-lg);
  color: var(--text-primary);
  padding-bottom: var(--space-3);
  border-bottom: 1px solid var(--divider);
}

.main-preview {
  flex-shrink: 0;
}

.image-wrapper {
  position: relative;
  width: 100%;
  aspect-ratio: 1;
  border-radius: var(--radius-lg);
  overflow: hidden;
  background: var(--bg-secondary);
  box-shadow: var(--shadow-md);
  cursor: pointer;
}

.image-wrapper img {
  width: 100%;
  height: 100%;
  object-fit: cover;
  transition: transform 0.5s var(--ease-default);
}

.image-wrapper:hover img {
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

.drag-overlay {
  position: absolute;
  inset: 0;
  background: rgba(224, 122, 95, 0.9);
  display: flex;
  align-items: center;
  justify-content: center;
  color: white;
  font-weight: var(--font-bold);
  font-size: var(--text-lg);
}

.no-preview {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
  color: var(--text-muted);
  aspect-ratio: 1;
  background: var(--bg-secondary);
  border-radius: var(--radius-lg);
}

/* Preview Navigation */
.preview-nav {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--space-3);
}

.nav-btn {
  padding: var(--space-2) var(--space-3);
  background: var(--bg-secondary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  font-size: var(--text-xs);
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

.nav-indicator {
  font-size: var(--text-sm);
  color: var(--text-muted);
  font-variant-numeric: tabular-nums;
}

/* Thumbnail List */
.thumbnail-list {
  display: grid;
  grid-template-columns: repeat(4, 1fr);
  gap: var(--space-2);
}

.thumbnail {
  aspect-ratio: 1;
  border-radius: var(--radius-md);
  overflow: hidden;
  cursor: pointer;
  position: relative;
  border: 2px solid transparent;
  transition: all var(--duration-fast);
}

.thumbnail:hover {
  transform: scale(1.05);
}

.thumbnail:hover .thumbnail-menu {
  opacity: 1;
  pointer-events: auto;
}

.thumbnail.active {
  border-color: var(--accent-primary);
}

.thumbnail.main {
  box-shadow: 0 0 0 2px var(--accent-secondary);
}

.thumbnail img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.main-badge {
  position: absolute;
  top: 2px;
  left: 2px;
  background: var(--accent-secondary);
  color: var(--text-inverse);
  font-size: 9px;
  padding: 1px 4px;
  border-radius: var(--radius-sm);
  font-weight: var(--font-bold);
}

.thumbnail-menu {
  position: absolute;
  bottom: 0;
  left: 0;
  right: 0;
  background: rgba(0, 0, 0, 0.8);
  padding: 4px;
  opacity: 0;
  pointer-events: none;
  transition: opacity var(--duration-fast);
}

.costume-select {
  width: 100%;
  padding: 2px 4px;
  background: var(--bg-secondary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
  font-size: 9px;
  color: var(--text-primary);
  cursor: pointer;
}

.costume-select:focus {
  outline: none;
  border-color: var(--accent-primary);
}

.upload-btn {
  margin-top: var(--space-2);
}

/* ===== Right Column: Content ===== */
.content-column {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.content-header {
  padding: var(--space-5) var(--space-6) var(--space-4);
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

.tab-content {
  flex: 1;
  overflow-y: auto;
  padding: var(--space-5) var(--space-6);
}

/* ===== Costumes Panel ===== */
.costumes-layout {
  display: grid;
  grid-template-columns: 220px 1fr;
  gap: var(--space-5);
  height: 100%;
}

.costume-list {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  overflow-y: auto;
}

.costume-item {
  display: flex;
  align-items: center;
  gap: var(--space-3);
  padding: var(--space-3);
  background: var(--bg-tertiary);
  border: 1px solid transparent;
  border-radius: var(--radius-md);
  cursor: pointer;
  transition: all var(--duration-fast);
}

.costume-item:hover {
  border-color: var(--border-medium);
  transform: translateX(4px);
}

.costume-item.active {
  border-color: var(--accent-primary);
  background: var(--accent-light);
}

.costume-thumb {
  width: 48px;
  height: 48px;
  border-radius: var(--radius-sm);
  overflow: hidden;
  flex-shrink: 0;
  background: var(--bg-hover);
}

.costume-thumb img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.costume-thumb.placeholder {
  background: linear-gradient(135deg, var(--bg-hover), var(--bg-tertiary));
}

.costume-info {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.costume-name {
  font-size: var(--text-sm);
  font-weight: var(--font-semibold);
  color: var(--text-primary);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.costume-count {
  font-size: 10px;
  color: var(--text-muted);
}

/* Costume Detail */
.costume-detail {
  display: flex;
  flex-direction: column;
  gap: var(--space-4);
  overflow-y: auto;
}

.detail-title {
  font-family: var(--font-display);
  font-size: var(--text-xl);
  font-weight: var(--font-normal);
  margin: 0;
  color: var(--text-primary);
}

.costume-preview-section {
  background: var(--bg-tertiary);
  border-radius: var(--radius-lg);
  padding: var(--space-4);
}

.preview-frame {
  aspect-ratio: 16 / 10;
  border-radius: var(--radius-md);
  overflow: hidden;
  background: var(--bg-secondary);
  cursor: pointer;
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
  margin-top: var(--space-3);
}

.costume-preview-nav button {
  padding: var(--space-1) var(--space-3);
  background: var(--bg-secondary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  cursor: pointer;
}

.no-costume-preview {
  text-align: center;
  padding: var(--space-8);
  color: var(--text-muted);
  font-size: var(--text-sm);
}

/* Prompt Section */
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
  max-height: 200px;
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

/* Action Buttons */
.action-buttons {
  display: flex;
  gap: var(--space-3);
}

.manage-section {
  margin-top: var(--space-2);
  padding-top: var(--space-4);
  border-top: 1px solid var(--divider);
  display: flex;
  justify-content: center;
}

/* Empty State */
.empty-costumes {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  padding: var(--space-10);
  text-align: center;
  color: var(--text-muted);
}

.empty-title {
  font-family: var(--font-display);
  font-size: var(--text-xl);
  font-weight: var(--font-normal);
  color: var(--text-primary);
  margin-bottom: var(--space-2);
}

/* ===== Config Panel ===== */
.config-panel {
  max-width: 600px;
}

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
  font-family: inherit;
}

.form-group input:focus,
.form-group textarea:focus,
.form-group select:focus {
  outline: none;
  border-color: var(--accent-primary);
  box-shadow: 0 0 0 3px var(--accent-light);
}

.form-group textarea {
  resize: vertical;
  font-family: var(--font-mono);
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

.value-with-copy {
  display: flex;
  align-items: center;
  gap: var(--space-3);
}

.info-row .value {
  font-size: var(--text-sm);
  font-weight: var(--font-medium);
  color: var(--text-primary);
}

.link {
  color: var(--accent-primary);
  text-decoration: none;
  font-size: var(--text-sm);
}

.link:hover {
  text-decoration: underline;
}

.add-costume-prompt {
  margin-top: var(--space-6);
  padding: var(--space-5);
  background: var(--accent-light);
  border: 1px dashed var(--accent-primary);
  border-radius: var(--radius-lg);
  text-align: center;
}

.add-costume-prompt p {
  margin: 0 0 var(--space-3) 0;
  color: var(--text-secondary);
  font-size: var(--text-sm);
}

/* ===== Info Panel ===== */
.metadata-grid {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: var(--space-4);
  max-width: 500px;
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

/* ===== Buttons ===== */
.btn-primary, .btn-secondary, .btn-text {
  display: inline-flex;
  align-items: center;
  justify-content: center;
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

.btn-secondary.full-width {
  width: 100%;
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

.btn-text.small {
  font-size: var(--text-xs);
  padding: var(--space-1) var(--space-2);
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
