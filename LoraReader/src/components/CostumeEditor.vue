<script setup>
import { ref, computed, watch } from 'vue';
import { parseNotesToCostumes, createDefaultCostume, isCharacterLora } from '../utils/costumeParser.js';

const props = defineProps({
  lora: { type: Object, required: true },
  currentPath: { type: String, required: true },
  allPreviews: { type: Array, default: () => [] }
});

const emit = defineEmits(['save', 'cancel']);

// Local state for editing
const localCostumes = ref([]);
const selectedIndex = ref(0);
const showPreviewSelector = ref(false);
const availablePreviews = ref([]);
const dragOverIndex = ref(null);
const uploadDragOver = ref(false); // 用于上传拖放区域的状态
const includeActivationAsDefault = ref(true); // 控制是否将触发词作为默认服装

// Initialize from props
watch(() => props.lora, (newLora) => {
  console.log('[CostumeEditor] watch triggered, lora:', newLora?.name);
  console.log('[CostumeEditor] existing costumes:', newLora?.costumes);
  
  if (newLora?.costumes && newLora.costumes.length > 0) {
    console.log('[CostumeEditor] Using existing costumes');
    localCostumes.value = JSON.parse(JSON.stringify(newLora.costumes));
  } else {
    console.log('[CostumeEditor] No existing costumes, trying to initialize');
    // 如果是人物类 LoRA 且没有服装，尝试从 notes 自动初始化
    if (isCharacterLora(newLora)) {
      console.log('[CostumeEditor] Is character LoRA');
      // 创建默认服装（从触发词）
      if (newLora?.config?.activation_text && includeActivationAsDefault.value) {
        console.log('[CostumeEditor] Adding default costume from activation text');
        const defaultCostume = createDefaultCostume(newLora.config.activation_text);
        localCostumes.value = [defaultCostume];
      } else {
        localCostumes.value = [];
      }
      
      // 尝试从 notes 解析其他服装
      if (newLora?.config?.notes) {
        console.log('[CostumeEditor] Parsing notes');
        const parsed = parseNotesToCostumes(newLora.config.notes);
        console.log('[CostumeEditor] Parsed costumes:', parsed.length);
        localCostumes.value = [...localCostumes.value, ...parsed];
      }
    } else {
      console.log('[CostumeEditor] Not a character LoRA');
      localCostumes.value = [];
    }
  }
  console.log('[CostumeEditor] Final costumes count:', localCostumes.value.length);
  selectedIndex.value = 0;
}, { immediate: true });

const selectedCostume = computed(() => localCostumes.value[selectedIndex.value]);

// Use passed allPreviews or fetch if not provided
watch(() => props.allPreviews, (newVal) => {
  availablePreviews.value = newVal || [];
}, { immediate: true });

// Add new costume
function addCostume() {
  const newIndex = localCostumes.value.length + 1;
  localCostumes.value.push({
    name: `服装${newIndex}`,
    prompt: '',
    previews: [],
    main_preview_index: 0,
    is_auto_detected: false
  });
  selectedIndex.value = localCostumes.value.length - 1;
}

// Remove costume
function removeCostume(index) {
  if (confirm('确定要删除这套服装吗？')) {
    localCostumes.value.splice(index, 1);
    if (selectedIndex.value >= localCostumes.value.length) {
      selectedIndex.value = Math.max(0, localCostumes.value.length - 1);
    }
  }
}

// Move costume up/down
function moveCostume(index, direction) {
  const newIndex = index + direction;
  if (newIndex >= 0 && newIndex < localCostumes.value.length) {
    const temp = localCostumes.value[index];
    localCostumes.value[index] = localCostumes.value[newIndex];
    localCostumes.value[newIndex] = temp;
    selectedIndex.value = newIndex;
  }
}

// Preview management
function addPreviewFromAvailable(previewPath) {
  if (!selectedCostume.value) return;
  if (!selectedCostume.value.previews.includes(previewPath)) {
    selectedCostume.value.previews.push(previewPath);
  }
  showPreviewSelector.value = false;
}

function removePreview(previewIndex) {
  if (!selectedCostume.value) return;
  selectedCostume.value.previews.splice(previewIndex, 1);
  if (selectedCostume.value.main_preview_index >= selectedCostume.value.previews.length) {
    selectedCostume.value.main_preview_index = Math.max(0, selectedCostume.value.previews.length - 1);
  }
}

function setMainPreview(index) {
  if (selectedCostume.value) {
    selectedCostume.value.main_preview_index = index;
  }
}

// File upload
async function handleFileUpload(event) {
   const file = event.target.files[0];
   if (!file || !selectedCostume.value) return;
   
   await uploadFile(file);
}

// Upload helper function
async function uploadFile(file) {
   if (!file || !selectedCostume.value) return;
   
   const formData = new FormData();
   formData.append('file', file);
   formData.append('lora_name', props.lora.base_name);
   formData.append('path', props.currentPath);
   
   try {
     const response = await fetch('http://localhost:5000/upload-preview', {
       method: 'POST',
       body: formData
     });
     
     if (response.ok) {
       const data = await response.json();
       // Build preview path from filename
       const previewPath = `/preview?path=${encodeURIComponent(props.currentPath)}&file=${encodeURIComponent(data.filename)}`;
       selectedCostume.value.previews.push(previewPath);
       // Also add to available previews
       if (!availablePreviews.value.includes(previewPath)) {
         availablePreviews.value.push(previewPath);
       }
     }
   } catch (error) {
     console.error('上传失败:', error);
     alert('上传预览图失败');
   } finally {
     uploadDragOver.value = false;
   }
}

// Drag and drop for file upload
function handleUploadDragOver(e) {
   e.preventDefault();
   uploadDragOver.value = true;
}

function handleUploadDragLeave() {
   uploadDragOver.value = false;
}

function handleUploadDrop(e) {
   e.preventDefault();
   uploadDragOver.value = false;
   
   const files = e.dataTransfer.files;
   if (files.length > 0) {
     const file = files[0];
     if (file.type.startsWith('image/')) {
       uploadFile(file);
     } else {
       alert('请只拖放图片文件');
     }
   }
}

// Drag and drop for reordering
function handleDragStart(index) {
  dragOverIndex.value = index;
}

function handleDragOver(index) {
  if (dragOverIndex.value !== null && dragOverIndex.value !== index) {
    moveCostume(dragOverIndex.value, index - dragOverIndex.value);
    dragOverIndex.value = index;
  }
}

function handleDragEnd() {
  dragOverIndex.value = null;
}

// Save
function save() {
  console.log('[CostumeEditor] save() called');
  // 如果不包含激活文本作为默认服装，则过滤掉 is_default 的服装
  let validCostumes = localCostumes.value;
  
  if (!includeActivationAsDefault.value) {
    validCostumes = localCostumes.value.filter(c => !c.is_default);
  }
  
  // 只过滤掉名称为空的服装（prompt可以为空，这是从notes解析的正常情况）
  validCostumes = validCostumes.filter(c => c.name.trim());
  
  console.log('[CostumeEditor] validCostumes count:', validCostumes.length);
  console.log('[CostumeEditor] emitting save with costumes:', validCostumes);
  
  emit('save', validCostumes);
}

// Parse from notes
function importFromNotes() {
  const notes = props.lora?.config?.notes;
  if (!notes) {
    alert('没有备注内容可导入');
    return;
  }
  
  // 使用 parseNotesToCostumes 函数解析
  const newCostumes = parseNotesToCostumes(notes);
  
  if (newCostumes.length > 0) {
    // 添加到现有服装列表
    localCostumes.value = [...localCostumes.value, ...newCostumes];
    selectedIndex.value = localCostumes.value.length - 1;
    alert(`成功导入 ${newCostumes.length} 套服装`);
  } else {
    alert('未能从备注中识别出服装格式');
  }
}
</script>

<template>
  <div class="costume-editor">
    <!-- Header -->
    <div class="editor-header">
      <h3>服装配置管理</h3>
      <div class="header-actions">
        <button class="btn-secondary" @click="importFromNotes">
          从备注导入
        </button>
        <button class="btn-primary" @click="addCostume">
          添加服装
        </button>
      </div>
    </div>

    <!-- Options -->
    <div class="editor-options">
      <label class="checkbox-label">
        <input type="checkbox" v-model="includeActivationAsDefault" />
        <span>将触发词作为"默认"服装</span>
      </label>
    </div>

    <div class="editor-layout">
      <!-- Left: Costume List -->
      <div class="costume-sidebar">
        <div v-if="localCostumes.length === 0" class="empty-list">
          暂无服装，点击"添加服装"开始
        </div>
        
        <div
          v-for="(costume, index) in localCostumes"
          :key="index"
          class="costume-card"
          :class="{ active: selectedIndex === index, dragging: dragOverIndex === index }"
          draggable="true"
          @click="selectedIndex = index"
          @dragstart="handleDragStart(index)"
          @dragover.prevent="handleDragOver(index)"
          @dragend="handleDragEnd"
        >
          <div class="card-main">
            <span class="drag-handle">⋮⋮</span>
            <div class="card-preview" v-if="costume.previews.length > 0">
              <img :src="`http://localhost:5000${costume.previews[costume.main_preview_index || 0]}`" />
              <span class="preview-count">{{ costume.previews.length }}</span>
            </div>
            <div class="card-preview placeholder" v-else>
            <span>图片</span>
            </div>
            <div class="card-info">
              <input
                v-model="costume.name"
                class="name-input"
                placeholder="服装名称"
                @click.stop
              />
              <span class="prompt-preview">{{ costume.prompt.substring(0, 30) }}...</span>
            </div>
          </div>
          
          <div class="card-actions">
            <button @click.stop="moveCostume(index, -1)" :disabled="index === 0">▲</button>
            <button @click.stop="moveCostume(index, 1)" :disabled="index === localCostumes.length - 1">▼</button>
            <button @click.stop="removeCostume(index)" class="danger">删除</button>
          </div>
        </div>
      </div>

      <!-- Right: Detail Editor -->
      <div class="detail-editor" v-if="selectedCostume">
        <div class="form-section">
          <label>服装名称</label>
          <input v-model="selectedCostume.name" placeholder="例如：校服、泳装" />
        </div>

        <div class="form-section">
          <label>提示词</label>
          <textarea
            v-model="selectedCostume.prompt"
            rows="5"
            placeholder="输入这套服装的提示词，包含服装特征、场景等"
          ></textarea>
        </div>

        <!-- Preview Management -->
        <div class="form-section">
          <label>
            预览图
            <span class="hint">点击设为封面，拖拽调整顺序</span>
          </label>
          
          <div class="preview-grid">
            <div
              v-for="(preview, idx) in selectedCostume.previews"
              :key="idx"
              class="preview-item"
              :class="{ main: selectedCostume.main_preview_index === idx }"
            >
              <img :src="`http://localhost:5000${preview}`" />
              <div class="preview-overlay">
                <button
                  v-if="selectedCostume.main_preview_index !== idx"
                  @click="setMainPreview(idx)"
                  title="设为主预览"
                >
                  <span class="star">*</span>
                </button>
                <span v-else class="main-badge">封面</span>
                  <button @click="removePreview(idx)" class="danger" title="删除">删除</button>
              </div>
            </div>
            
            <!-- Add Preview Buttons -->
            <div class="add-preview"
              @dragover.prevent="handleUploadDragOver"
              @dragleave="handleUploadDragLeave"
              @drop.prevent="handleUploadDrop"
              :class="{ 'drag-over': uploadDragOver }">
              <button @click="showPreviewSelector = true">
                <span>选择</span>
                从现有选择
              </button>
              <div class="upload-zone">
                <label class="upload-btn">
                  <span>上传</span>
                  上传新图
                  <input type="file" accept="image/*" @change="handleFileUpload" hidden />
                </label>
                <span class="divider">或</span>
                <div class="drag-hint">拖动图片到此</div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- Empty State -->
      <div class="detail-editor empty" v-else>
        <div class="empty-message">
          <span class="icon">服装</span>
          <p>选择左侧服装进行编辑，或添加新服装</p>
        </div>
      </div>
    </div>

    <!-- Footer Actions -->
    <div class="editor-footer">
      <button class="btn-secondary" @click="emit('cancel')">取消</button>
      <button class="btn-primary" @click="save">保存配置</button>
    </div>

    <!-- Preview Selector Modal -->
    <div v-if="showPreviewSelector" class="preview-modal" @click.self="showPreviewSelector = false">
      <div class="modal-content">
        <div class="modal-header">
          <h4>选择预览图</h4>
          <button @click="showPreviewSelector = false">×</button>
        </div>
        <div class="preview-gallery">
          <div
            v-for="preview in availablePreviews"
            :key="preview"
            class="gallery-item"
            :class="{ selected: selectedCostume?.previews?.includes(preview) }"
            @click="addPreviewFromAvailable(preview)"
          >
            <img :src="`http://localhost:5000${preview}`" />
            <div v-if="selectedCostume?.previews?.includes(preview)" class="selected-badge">✓</div>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.costume-editor {
  display: flex;
  flex-direction: column;
  height: 100%;
  gap: var(--space-4);
}

.editor-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding-bottom: var(--space-4);
  border-bottom: 1px solid var(--divider);
}

.editor-header h3 {
  font-family: var(--font-display);
  font-size: var(--text-lg);
  font-weight: var(--font-normal);
  margin: 0;
}

.header-actions {
  display: flex;
  gap: var(--space-3);
}

.editor-options {
  padding: var(--space-3);
  background: var(--bg-tertiary);
  border-radius: var(--radius-md);
  margin-bottom: var(--space-2);
}

.checkbox-label {
  display: flex;
  align-items: center;
  gap: var(--space-2);
  cursor: pointer;
  font-size: var(--text-sm);
  color: var(--text-primary);
}

.checkbox-label input[type="checkbox"] {
  cursor: pointer;
  width: 16px;
  height: 16px;
}

.editor-layout {
  display: grid;
  grid-template-columns: 280px 1fr;
  gap: var(--space-4);
  flex: 1;
  overflow: hidden;
}

/* Sidebar */
.costume-sidebar {
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  padding-right: var(--space-2);
}

.empty-list {
  text-align: center;
  color: var(--text-muted);
  padding: var(--space-8);
  font-size: var(--text-sm);
}

.costume-card {
  display: flex;
  flex-direction: column;
  background: var(--bg-tertiary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  padding: var(--space-3);
  cursor: pointer;
  transition: all var(--duration-fast);
}

.costume-card:hover {
  border-color: var(--border-medium);
  transform: translateX(2px);
}

.costume-card.active {
  border-color: var(--accent-primary);
  background: var(--accent-light);
}

.costume-card.dragging {
  opacity: 0.5;
}

.card-main {
  display: flex;
  align-items: center;
  gap: var(--space-2);
}

.drag-handle {
  color: var(--text-muted);
  cursor: grab;
  font-size: var(--text-xs);
}

.card-preview {
  width: 48px;
  height: 48px;
  border-radius: var(--radius-sm);
  overflow: hidden;
  position: relative;
  flex-shrink: 0;
}

.card-preview img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.card-preview.placeholder {
  background: var(--bg-hover);
  display: flex;
  align-items: center;
  justify-content: center;
  font-size: var(--text-lg);
}

.preview-count {
  position: absolute;
  bottom: 2px;
  right: 2px;
  background: var(--accent-primary);
  color: var(--text-inverse);
  font-size: 9px;
  padding: 1px 4px;
  border-radius: var(--radius-full);
}

.card-info {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: var(--space-1);
}

.name-input {
  background: transparent;
  border: none;
  font-size: var(--text-sm);
  font-weight: var(--font-semibold);
  color: var(--text-primary);
  padding: 0;
  width: 100%;
}

.name-input:focus {
  outline: none;
  border-bottom: 1px solid var(--accent-primary);
}

.prompt-preview {
  font-size: 10px;
  color: var(--text-muted);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.card-actions {
  display: flex;
  gap: var(--space-1);
  margin-top: var(--space-2);
  padding-top: var(--space-2);
  border-top: 1px solid var(--divider);
}

.card-actions button {
  flex: 1;
  padding: var(--space-1);
  background: var(--bg-secondary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-sm);
  font-size: var(--text-xs);
  cursor: pointer;
}

.card-actions button:disabled {
  opacity: 0.3;
  cursor: not-allowed;
}

.card-actions button.danger {
  color: var(--error);
}

/* Detail Editor */
.detail-editor {
  overflow-y: auto;
  display: flex;
  flex-direction: column;
  gap: var(--space-5);
  padding-right: var(--space-2);
}

.detail-editor.empty {
  align-items: center;
  justify-content: center;
}

.empty-message {
  text-align: center;
  color: var(--text-muted);
}

.empty-message .icon {
  font-size: var(--text-4xl);
  display: block;
  margin-bottom: var(--space-3);
}

.form-section {
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
}

.form-section label {
  font-size: var(--text-xs);
  font-weight: var(--font-semibold);
  color: var(--text-muted);
  text-transform: uppercase;
  letter-spacing: 0.5px;
}

.form-section .hint {
  font-weight: var(--font-normal);
  color: var(--text-muted);
  text-transform: none;
  margin-left: var(--space-2);
}

.form-section input,
.form-section textarea {
  padding: var(--space-3);
  background: var(--bg-tertiary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  font-size: var(--text-sm);
  color: var(--text-primary);
  font-family: inherit;
}

.form-section input:focus,
.form-section textarea:focus {
  outline: none;
  border-color: var(--accent-primary);
  box-shadow: 0 0 0 3px var(--accent-light);
}

.form-section textarea {
  resize: vertical;
  font-family: var(--font-mono);
  line-height: 1.6;
}

/* Preview Grid */
.preview-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(100px, 1fr));
  gap: var(--space-3);
}

.preview-item {
  aspect-ratio: 1;
  border-radius: var(--radius-md);
  overflow: hidden;
  position: relative;
  border: 2px solid transparent;
  cursor: pointer;
}

.preview-item.main {
  border-color: var(--accent-primary);
  box-shadow: 0 0 0 2px var(--accent-light);
}

.preview-item img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.preview-overlay {
  position: absolute;
  inset: 0;
  background: rgba(0, 0, 0, 0.5);
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--space-2);
  opacity: 0;
  transition: opacity var(--duration-fast);
}

.preview-item:hover .preview-overlay {
  opacity: 1;
}

.preview-overlay button {
  width: 32px;
  height: 32px;
  border-radius: var(--radius-full);
  background: var(--bg-secondary);
  border: none;
  cursor: pointer;
  font-size: var(--text-sm);
}

.preview-overlay button.danger {
  background: var(--error);
  color: var(--text-inverse);
}

.main-badge {
  background: var(--accent-primary);
  color: var(--text-inverse);
  padding: var(--space-1) var(--space-2);
  border-radius: var(--radius-sm);
  font-size: 10px;
  font-weight: var(--font-bold);
}

/* Add Preview */
.add-preview {
  aspect-ratio: 1;
  border: 2px dashed var(--border-medium);
  border-radius: var(--radius-md);
  display: flex;
  flex-direction: column;
  gap: var(--space-2);
  align-items: center;
  justify-content: center;
  transition: all var(--duration-fast);
}

.add-preview.drag-over {
  border-color: var(--accent-primary);
  background: var(--accent-light);
}

.upload-zone {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--space-2);
  width: 100%;
}

.divider {
  font-size: var(--text-xs);
  color: var(--text-muted);
}

.drag-hint {
  font-size: var(--text-xs);
  color: var(--text-muted);
  text-align: center;
  line-height: 1.4;
}

.add-preview button,
.add-preview .upload-btn {
  padding: var(--space-2) var(--space-3);
  background: var(--bg-secondary);
  border: 1px solid var(--border-light);
  border-radius: var(--radius-md);
  font-size: var(--text-xs);
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: var(--space-1);
  transition: all var(--duration-fast);
}

.add-preview button:hover,
.add-preview .upload-btn:hover {
  background: var(--bg-hover);
  border-color: var(--border-medium);
}

/* Footer */
.editor-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--space-3);
  padding-top: var(--space-4);
  border-top: 1px solid var(--divider);
}

/* Buttons */
.btn-primary, .btn-secondary {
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
}

.btn-secondary {
  background: var(--bg-tertiary);
  color: var(--text-primary);
  border: 1px solid var(--border-light);
}

.btn-secondary:hover {
  background: var(--bg-hover);
}

/* Modal */
.preview-modal {
  position: fixed;
  inset: 0;
  background: rgba(0, 0, 0, 0.7);
  backdrop-filter: blur(8px);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 100;
  padding: var(--space-6);
}

.modal-content {
  background: var(--bg-secondary);
  border-radius: var(--radius-xl);
  width: 100%;
  max-width: 800px;
  max-height: 80vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.modal-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--space-4) var(--space-6);
  border-bottom: 1px solid var(--divider);
}

.modal-header h4 {
  margin: 0;
  font-family: var(--font-display);
  font-size: var(--text-lg);
  font-weight: var(--font-normal);
}

.modal-header button {
  width: 32px;
  height: 32px;
  border-radius: var(--radius-full);
  background: var(--bg-tertiary);
  border: none;
  font-size: var(--text-xl);
  cursor: pointer;
}

.preview-gallery {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(120px, 1fr));
  gap: var(--space-3);
  padding: var(--space-4) var(--space-6);
  overflow-y: auto;
}

.gallery-item {
  aspect-ratio: 1;
  border-radius: var(--radius-md);
  overflow: hidden;
  cursor: pointer;
  position: relative;
  border: 2px solid transparent;
  transition: all var(--duration-fast);
}

.gallery-item:hover {
  transform: scale(1.05);
}

.gallery-item.selected {
  border-color: var(--accent-primary);
  opacity: 0.6;
}

.gallery-item img {
  width: 100%;
  height: 100%;
  object-fit: cover;
}

.selected-badge {
  position: absolute;
  top: var(--space-2);
  right: var(--space-2);
  width: 24px;
  height: 24px;
  background: var(--accent-primary);
  color: var(--text-inverse);
  border-radius: var(--radius-full);
  display: flex;
  align-items: center;
  justify-content: center;
  font-weight: var(--font-bold);
}
</style>
