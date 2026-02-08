<script setup>
import { ref, watch, computed } from 'vue';
import { gsap } from 'gsap';
import { TransitionGroup } from 'vue';
import { globalLoraMap, updateLoraData, globalState, initializeLoraCostumes, getCostumeCount } from '../utils/globalVar';

const props = defineProps({
    currentPath: {
        type: String,
        default: '/'
    },
    isExpanded: {  // 添加新的 prop
        type: Boolean,
        default: true
    },
    isFilterExpanded: {  // 新增属性
        type: Boolean,
        default: true
    },
    activeFilters: {  // 新增
        type: Object,
        default: () => ({
            versions: [],
            dims: [],
            alphas: []
        })
    },
    showAllMode: { // 添加新的属性
        type: Boolean,
        default: false
    }
});

const emit = defineEmits(['filter-expand-change', 'lora-files-change']);

const loraFiles = ref([]);
const error = ref('');
const loading = ref(false);
const searchQuery = ref('');

// 添加排序相关的响应式变量
const sortBy = ref('name');  // 'name' | 'created' | 'modified'
const sortOrder = ref('asc'); // 'asc' | 'desc'

// 添加视图模式状态
const viewMode = ref('grid'); // 'grid' | 'gallery'
const viewModes = [
    { id: 'grid', icon: '⊞', label: '网格视图' },
    { id: 'gallery', icon: '🖼️', label: '画廊视图' }
];

function toggleViewMode() {
    viewMode.value = viewMode.value === 'grid' ? 'gallery' : 'grid';
}

const filteredLoraFiles = computed(() => {
    console.log('开始筛选，当前文件数:', Array.from(globalLoraMap.value.values()).length);
    let result = Array.from(globalLoraMap.value.values());
    
    // 应用搜索过滤
    if (searchQuery.value) {
        const query = searchQuery.value.toLowerCase();
        result = result.filter(lora => 
            lora.base_name.toLowerCase().includes(query)
        );
    }
    
    // 获取筛选条件
    const filters = {
        versions: props.activeFilters.versions || [],
        dims: props.activeFilters.dims || [],
        alphas: props.activeFilters.alphas || [],
        baseModels: props.activeFilters.baseModels || []  // 添加基础模型筛选
    };

    // 基础模型筛选
    if (filters.baseModels.length > 0) {
        result = result.filter(lora => {
            const baseModel = lora.metadata?.base_model;
            // 如果筛选包含 SDXL-Illustrious，同时检查 works_in_illustrious 标记
            if (filters.baseModels.includes('SDXL-Illustrious')) {
                return baseModel === 'SDXL-Illustrious' || 
                       lora.config?.works_in_illustrious;
            }
            return filters.baseModels.includes(baseModel);
        });
    }

    // 版本筛选
    if (filters.versions.length > 0) {
        result = result.filter(lora => {
            const version = lora.metadata?.ss_base_model_version;
            console.log('检查版本:', version, '是否在', filters.versions);
            return filters.versions.includes(version);
        });
    }

    // 维度筛选
    if (filters.dims.length > 0) {
        result = result.filter(lora => {
            const dim = lora.metadata?.ss_network_dim;
            console.log('检查维度:', dim, '是否在', filters.dims);
            return filters.dims.includes(dim);
        });
    }

    // Alpha值筛选
    if (filters.alphas.length > 0) {
        result = result.filter(lora => {
            const alpha = lora.metadata?.ss_network_alpha;
            console.log('检查Alpha:', alpha, '是否在', filters.alphas);
            return filters.alphas.includes(alpha);
        });
    }

    // 添加排序逻辑
    result.sort((a, b) => {
        let compareValue;
        switch (sortBy.value) {
            case 'name':
                compareValue = a.name.localeCompare(b.name);
                break;
            case 'created':
                compareValue = (a.metadata?.created_time || 0) - (b.metadata?.created_time || 0);
                break;
            case 'modified':
                compareValue = (a.metadata?.modified_time || 0) - (b.metadata?.modified_time || 0);
                break;
            default:
                compareValue = 0;
        }
        return sortOrder.value === 'asc' ? compareValue : -compareValue;
    });

    console.log('筛选后文件数:', result.length);
    return result;
});

// 修改点击处理方法
function handleLoraClick(lora) {
    // 在打开 LoraDetail 时，传递当前的筛选状态
    const loraWithFilters = {
        ...lora,
        activeFilters: props.activeFilters  // 保存当前的筛选状态
    };
    globalState.openLoraDetail(loraWithFilters);
}

// 移除不需要的状态和方法
const selectedLora = ref(null);
const showDetail = ref(false);

// GSAP 动画
const onBeforeEnter = (el) => {
    el.style.opacity = 0;
    el.style.transform = 'scale(0.6)';
};

const onEnter = (el, done) => {
    gsap.to(el, {
        opacity: 1,
        scale: 1,
        duration: 0.3,
        onComplete: done
    });
};

const onLeave = (el, done) => {
    gsap.to(el, {
        opacity: 0,
        scale: 0.6,
        duration: 0.3,
        onComplete: done
    });
};

async function loadLoraFiles(path) {
    loading.value = true;
    error.value = '';  // 清除之前的错误
    try {
        // 根据模式选择不同的 API 端点
        const endpoint = props.showAllMode ? 
            'http://localhost:5000/scan-all-loras' : 
            `http://localhost:5000/lora-files?path=${encodeURIComponent(path.replace(/\/+/g, '/'))}`;

        const response = await fetch(endpoint);
        if (!response.ok) {
            throw new Error(`HTTP error! status: ${response.status}`);
        }
        const data = await response.json();
        
        if (data.error) {
            error.value = data.error;
        } else {
            // 暂存当前选中的文件名
            const selectedLoraName = selectedLora.value?.name;
            
            updateLoraData(data.lora_files);
            
            // 初始化每个 LoRA 的服装数据
            for (const lora of data.lora_files) {
                initializeLoraCostumes(lora);
            }
            
            emit('lora-files-change', data.lora_files);
            
            // 如果之前有选中的文件，找到并更新它
            if (selectedLoraName && showDetail.value) {
                const updatedLora = globalLoraMap.value.get(selectedLoraName);
                if (updatedLora) {
                    selectedLora.value = updatedLora;
                }
            }
        }
    } catch (err) {
        error.value = `加载失败: ${err.message}`;
        console.error('Error loading lora files:', err);
    } finally {
        loading.value = false;
    }
}

// 监听 showAllMode 的变化
watch(() => props.showAllMode, () => {
    loadLoraFiles(props.currentPath);
});

const refreshLoraFiles = () => {
    loadLoraFiles(props.currentPath);
};

watch(() => props.currentPath, (newPath) => {
    loadLoraFiles(newPath);
}, { immediate: true });

// 添加切换排序的方法
function toggleSort(field) {
    if (sortBy.value === field) {
        sortOrder.value = sortOrder.value === 'asc' ? 'desc' : 'asc';
    } else {
        sortBy.value = field;
        sortOrder.value = 'asc';
    }
}

// 添加拖拽相关函数
const draggingItem = ref(null);
const ghostImage = ref(null);

// 移除旧的重复函数
// const draggingLora = ref(null);
// function handleDragStart(event, lora) { ... }
// function handleDragEnd(event) { ... }

// 合并并优化拖拽处理函数
function handleDragStart(event, lora) {
    draggingItem.value = lora;
    event.dataTransfer.setData('application/json', JSON.stringify({
        type: 'lora',
        data: lora,
        sourcePath: props.currentPath
    }));

    // 创建拖动时的预览图
    if (lora.has_preview) {
        const img = new Image();
        img.src = `http://localhost:5000${lora.preview_path}`;
        img.onload = () => {
            // 创建一个离屏的canvas来绘制带效果的预览图
            const canvas = document.createElement('canvas');
            canvas.width = img.width;
            canvas.height = img.height;
            const ctx = canvas.getContext('2d');
            
            // 添加半透明效果
            ctx.globalAlpha = 0.7;
            ctx.drawImage(img, 0, 0);
            
            // 设置拖动预览图
            event.dataTransfer.setDragImage(canvas, img.width / 2, img.height / 2);
        };
        ghostImage.value = img;
    }

    // 添加拖动样式
    event.target.classList.add('dragging');
}

function handleDragEnd(event) {
    draggingItem.value = null;
    ghostImage.value = null;
    event.target.classList.remove('dragging');
}

</script>

<template>
    <div class="lora-viewer" :class="{ 
        'list-collapsed': !isExpanded,
        'filter-collapsed': !isFilterExpanded,
        [`view-${viewMode}`]: true,
        'all-mode': showAllMode
    }">
        <div class="header-controls">
            <div class="search-section">
                <input 
                    type="text" 
                    v-model="searchQuery"
                    placeholder="搜索 Lora..."
                    class="search-input"
                />
                <button 
                    class="view-mode-toggle"
                    :class="{ active: viewMode === 'gallery' }"
                    @click="toggleViewMode"
                    :title="viewMode === 'grid' ? '切换到画廊视图' : '切换到网格视图'"
                >
                    {{ viewMode === 'grid' ? '🖼️' : '⊞' }}
                </button>
            </div>
            <div class="sort-controls">
                <button 
                    @click="toggleSort('name')"
                    :class="{ active: sortBy === 'name' }"
                    class="sort-btn"
                >
                    文件名
                    <span class="sort-indicator" v-if="sortBy === 'name'">
                        {{ sortOrder === 'asc' ? '↑' : '↓' }}
                    </span>
                </button>
                <button 
                    @click="toggleSort('created')"
                    :class="{ active: sortBy === 'created' }"
                    class="sort-btn"
                >
                    创建时间
                    <span class="sort-indicator" v-if="sortBy === 'created'">
                        {{ sortOrder === 'asc' ? '↑' : '↓' }}
                    </span>
                </button>
                <button 
                    @click="toggleSort('modified')"
                    :class="{ active: sortBy === 'modified' }"
                    class="sort-btn"
                >
                    修改时间
                    <span class="sort-indicator" v-if="sortBy === 'modified'">
                        {{ sortOrder === 'asc' ? '↑' : '↓' }}
                    </span>
                </button>
            </div>
        </div>
        
<!-- 骨架屏加载状态 -->
        <div v-if="loading" class="skeleton-grid">
            <div v-for="n in 12" :key="n" class="skeleton-card">
                <div class="skeleton-image"></div>
                <div class="skeleton-content">
                    <div class="skeleton-title"></div>
                    <div class="skeleton-tags">
                        <div class="skeleton-tag"></div>
                        <div class="skeleton-tag"></div>
                    </div>
                </div>
            </div>
        </div>
        <div v-else-if="error" class="error">
            {{ error }}
        </div>
        <TransitionGroup 
            v-else 
            :tag="viewMode === 'grid' ? 'div' : 'div'"
            :class="['lora-container', `layout-${viewMode}`]"
            @before-enter="onBeforeEnter"
            @enter="onEnter"
            @leave="onLeave"
        >
            <div v-for="lora in filteredLoraFiles" 
                 :key="lora.name" 
                 :class="['lora-item', `item-${viewMode}`, { 
                     'dragging': lora === draggingItem,
                     'can-drag': !draggingItem
                 }]"
                 @click="handleLoraClick(lora)"
                 draggable="true"
                 @dragstart="handleDragStart($event, lora)"
                 @dragend="handleDragEnd">
                <div :class="['preview', `preview-${viewMode}`]">
                    <img v-if="lora.has_preview" 
                         :src="`http://localhost:5000${lora.preview_path}`" 
                         :alt="lora.name"
                         loading="lazy"
                    />
                    <div v-else class="no-preview">无预览图</div>
                </div>
                <div :class="['info', `info-${viewMode}`]">
                    <div class="name">{{ lora.name.replace('.safetensors', '') }}</div>
                    <div class="metadata" v-if="lora.metadata">
                        <span class="model-tag">{{ lora.metadata.base_model }}</span>
                        <span class="version-tag">
                            SD {{ lora.metadata.ss_base_model_version || 'Unknown' }}
                        </span>
                        <span v-if="getCostumeCount(lora) > 0" class="costume-badge">
                            {{ getCostumeCount(lora) > 9 ? '9+' : getCostumeCount(lora) }}套服装
                        </span>
                        <div class="metadata-details" v-if="lora.metadata.ss_network_dim">
                            <span class="detail-tag">
                                Dim: {{ lora.metadata.ss_network_dim }}
                            </span>
                            <span class="detail-tag" v-if="lora.metadata.ss_network_alpha">
                                Alpha: {{ lora.metadata.ss_network_alpha }}
                            </span>
                        </div>
                    </div>
                </div>
            </div>
        </TransitionGroup>
        
        <button class="refresh-btn" @click="refreshLoraFiles">🔄</button>
    </div>
</template>

<style scoped>
/* ============================================
   LoraViewer - 有机现代风格
   使用 Design System 变量
   ============================================ */

.lora-viewer {
    padding-top: 10rem;
    min-height: 100vh;
}

/* Header Controls */
.header-controls {
    position: fixed;
    top: 0;
    left: 300px;
    right: 300px;
    z-index: var(--z-sticky);
    background: linear-gradient(to bottom, var(--bg-primary), rgba(250, 248, 246, 0.95));
    backdrop-filter: blur(12px);
    padding: var(--space-5) var(--space-6);
    border-bottom: 1px solid var(--divider);
    display: flex;
    flex-direction: column;
    gap: var(--space-4);
    transition: all var(--duration-normal) var(--ease-default);
}

.list-collapsed .header-controls {
    left: 40px;
}

.filter-collapsed .header-controls {
    right: 40px;
}

.list-collapsed.filter-collapsed .header-controls {
    left: 40px;
    right: 40px;
}

/* Search Section */
.search-section {
    display: flex;
    align-items: center;
    gap: var(--space-4);
    width: 100%;
    max-width: 600px;
    margin: 0 auto;
}

.search-input {
    flex: 1;
    padding: var(--space-4) var(--space-5);
    border: 1px solid var(--border-light);
    border-radius: var(--radius-lg);
    font-size: var(--text-base);
    background-color: var(--bg-secondary);
    box-shadow: var(--shadow-sm);
    transition: all var(--duration-fast) var(--ease-default);
}

.search-input:hover {
    border-color: var(--border-medium);
}

.search-input:focus {
    outline: none;
    border-color: var(--accent-primary);
    box-shadow: 0 0 0 3px var(--accent-light), var(--shadow-md);
}

/* View Mode Toggle */
.view-mode-toggle {
    display: flex;
    align-items: center;
    justify-content: center;
    width: 44px;
    height: 44px;
    border-radius: var(--radius-md);
    background-color: var(--bg-secondary);
    border: 1px solid var(--border-light);
    font-size: var(--text-lg);
    cursor: pointer;
    transition: all var(--duration-fast) var(--ease-default);
    box-shadow: var(--shadow-sm);
}

.view-mode-toggle:hover {
    background-color: var(--bg-tertiary);
    border-color: var(--border-medium);
    transform: translateY(-1px);
}

.view-mode-toggle.active {
    background-color: var(--accent-primary);
    border-color: var(--accent-primary);
    color: var(--text-inverse);
    box-shadow: var(--shadow-md);
}

/* Sort Controls */
.sort-controls {
    display: flex;
    justify-content: center;
    gap: var(--space-3);
    flex-wrap: wrap;
}

.sort-btn {
    display: inline-flex;
    align-items: center;
    gap: var(--space-2);
    padding: var(--space-2) var(--space-4);
    font-size: var(--text-sm);
    font-weight: var(--font-medium);
    color: var(--text-secondary);
    background-color: transparent;
    border: 1px solid transparent;
    border-radius: var(--radius-full);
    cursor: pointer;
    transition: all var(--duration-fast) var(--ease-default);
}

.sort-btn:hover {
    color: var(--text-primary);
    background-color: var(--bg-tertiary);
}

.sort-btn.active {
    color: var(--accent-primary);
    background-color: var(--accent-light);
    border-color: var(--accent-primary);
}

.sort-indicator {
    font-size: var(--text-xs);
    opacity: 0.8;
}

/* Grid Layout */
.layout-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
    gap: var(--space-5);
    padding: var(--space-6);
}

/* Gallery Layout */
.layout-gallery {
    columns: 4 260px;
    column-gap: var(--space-5);
    padding: var(--space-6);
}

/* Error State */
.error {
    max-width: 400px;
    margin: var(--space-10) auto;
    padding: var(--space-6);
    background: linear-gradient(135deg, rgba(231, 76, 60, 0.1), rgba(231, 76, 60, 0.05));
    border: 1px solid rgba(231, 76, 60, 0.2);
    border-radius: var(--radius-lg);
    text-align: center;
    color: var(--error);
}

.error::before {
    content: '⚠️';
    display: block;
    font-size: var(--text-3xl);
    margin-bottom: var(--space-3);
}

/* ============================================
   Grid Mode Card Styles
   ============================================ */
.item-grid {
    display: flex;
    flex-direction: column;
    background-color: var(--bg-secondary);
    border-radius: var(--radius-lg);
    overflow: hidden;
    box-shadow: var(--shadow-md);
    cursor: pointer;
    transition: all var(--duration-normal) var(--ease-default);
    border: 1px solid var(--border-light);
}

.item-grid:hover {
    transform: translateY(-4px);
    box-shadow: var(--shadow-hover);
    border-color: var(--accent-primary);
}

.item-grid:hover .preview-grid img {
    transform: scale(1.03);
}

.preview-grid {
    position: relative;
    aspect-ratio: 1;
    background: linear-gradient(135deg, var(--bg-tertiary), var(--bg-hover));
    display: flex;
    align-items: center;
    justify-content: center;
    overflow: hidden;
}

.preview-grid img {
    width: 100%;
    height: 100%;
    object-fit: cover;
    transition: transform var(--duration-slow) var(--ease-default);
}

.preview-grid .no-preview {
    display: flex;
    flex-direction: column;
    align-items: center;
    gap: var(--space-2);
    color: var(--text-muted);
    font-size: var(--text-sm);
}

.preview-grid .no-preview::before {
    content: '🖼️';
    font-size: var(--text-2xl);
    opacity: 0.5;
}

.info-grid {
    padding: var(--space-4);
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
}

.info-grid .name {
    font-family: var(--font-display);
    font-size: var(--text-lg);
    font-weight: var(--font-normal);
    color: var(--text-primary);
    line-height: var(--leading-tight);
    overflow: hidden;
    text-overflow: ellipsis;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
}

.metadata {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
}

.model-tag {
    display: inline-flex;
    align-items: center;
    padding: var(--space-1) var(--space-3);
    background-color: var(--accent-light);
    color: var(--accent-primary);
    font-size: var(--text-xs);
    font-weight: var(--font-semibold);
    border-radius: var(--radius-full);
    border: 1px solid rgba(224, 122, 95, 0.2);
}

.version-tag {
    display: inline-flex;
    align-items: center;
    padding: var(--space-1) var(--space-3);
    background-color: var(--bg-tertiary);
    color: var(--text-secondary);
    font-size: var(--text-xs);
    font-weight: var(--font-medium);
    border-radius: var(--radius-full);
}

.metadata-details {
    display: flex;
    flex-wrap: wrap;
    gap: var(--space-2);
    margin-top: var(--space-1);
}

.detail-tag {
    display: inline-flex;
    align-items: center;
    padding: var(--space-1) var(--space-2);
    background-color: transparent;
    color: var(--text-muted);
    font-family: var(--font-mono);
    font-size: var(--text-xs);
    border-radius: var(--radius-sm);
    border: 1px solid var(--border-light);
}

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

/* ============================================
   Gallery Mode Card Styles
   ============================================ */
.item-gallery {
    break-inside: avoid;
    margin-bottom: var(--space-5);
    background-color: var(--bg-secondary);
    border-radius: var(--radius-lg);
    box-shadow: var(--shadow-md);
    overflow: hidden;
    cursor: pointer;
    transition: all var(--duration-normal) var(--ease-default);
    border: 1px solid var(--border-light);
    position: relative;
}

.item-gallery:hover {
    transform: translateY(-6px);
    box-shadow: var(--shadow-hover);
    border-color: var(--accent-primary);
}

.item-gallery:hover .preview-gallery img {
    transform: scale(1.02);
}

.preview-gallery {
    width: 100%;
    position: relative;
    background: linear-gradient(135deg, var(--bg-tertiary), var(--bg-hover));
    overflow: hidden;
}

.preview-gallery img {
    width: 100%;
    height: auto;
    display: block;
    transition: transform var(--duration-slow) var(--ease-default);
}

.info-gallery {
    padding: var(--space-4);
    background: var(--bg-secondary);
}

.info-gallery .name {
    font-family: var(--font-display);
    font-size: var(--text-base);
    font-weight: var(--font-normal);
    color: var(--text-primary);
    margin-bottom: var(--space-2);
    overflow: hidden;
    text-overflow: ellipsis;
    display: -webkit-box;
    -webkit-line-clamp: 2;
    -webkit-box-orient: vertical;
}

/* Staggered Animation for Gallery */
.layout-gallery .item-gallery {
    animation: fadeSlideUp 0.5s var(--ease-out) forwards;
    animation-delay: calc(var(--index, 0) * 50ms);
    opacity: 0;
}

/* ============================================
   Skeleton Loading States
   ============================================ */
.skeleton-grid {
    display: grid;
    grid-template-columns: repeat(auto-fill, minmax(240px, 1fr));
    gap: var(--space-5);
    padding: var(--space-6);
}

.skeleton-card {
    background-color: var(--bg-secondary);
    border-radius: var(--radius-lg);
    overflow: hidden;
    box-shadow: var(--shadow-sm);
    border: 1px solid var(--border-light);
}

.skeleton-image {
    aspect-ratio: 1;
    background: linear-gradient(
        90deg,
        var(--bg-tertiary) 25%,
        var(--bg-hover) 50%,
        var(--bg-tertiary) 75%
    );
    background-size: 200% 100%;
    animation: shimmer 1.5s infinite;
}

.skeleton-content {
    padding: var(--space-4);
    display: flex;
    flex-direction: column;
    gap: var(--space-3);
}

.skeleton-title {
    height: 20px;
    width: 80%;
    background: linear-gradient(
        90deg,
        var(--bg-tertiary) 25%,
        var(--bg-hover) 50%,
        var(--bg-tertiary) 75%
    );
    background-size: 200% 100%;
    animation: shimmer 1.5s infinite;
    border-radius: var(--radius-sm);
}

.skeleton-tags {
    display: flex;
    gap: var(--space-2);
}

.skeleton-tag {
    height: 16px;
    width: 60px;
    background: linear-gradient(
        90deg,
        var(--bg-tertiary) 25%,
        var(--bg-hover) 50%,
        var(--bg-tertiary) 75%
    );
    background-size: 200% 100%;
    animation: shimmer 1.5s infinite;
    border-radius: var(--radius-full);
}

/* ============================================
   Drag & Drop Styles
   ============================================ */
.lora-item {
    cursor: grab;
    transform-origin: center;
    transition: all var(--duration-normal) var(--ease-default);
}

.lora-item:active {
    cursor: grabbing;
}

.lora-item.dragging {
    opacity: 0.6;
    transform: scale(0.96) rotate(1deg);
    box-shadow: var(--shadow-lg);
    cursor: grabbing;
}

.lora-item.dragging::after {
    content: '';
    position: absolute;
    inset: 0;
    border: 2px dashed var(--accent-primary);
    border-radius: var(--radius-lg);
    pointer-events: none;
}

.lora-item:not(.dragging):hover {
    border-color: var(--accent-primary);
}

/* ============================================
   Refresh Button
   ============================================ */
.refresh-btn {
    position: fixed;
    bottom: 100px;
    right: var(--space-6);
    width: 56px;
    height: 56px;
    border-radius: var(--radius-full);
    background-color: var(--accent-primary);
    color: var(--text-inverse);
    font-size: var(--text-xl);
    box-shadow: var(--shadow-md);
    z-index: var(--z-fixed);
    display: flex;
    align-items: center;
    justify-content: center;
    transition: all var(--duration-normal) var(--ease-spring);
}

.refresh-btn:hover {
    background-color: var(--accent-hover);
    transform: scale(1.1) rotate(180deg);
    box-shadow: var(--shadow-lg);
}

.refresh-btn:active {
    transform: scale(0.95);
}

/* ============================================
   All Mode Visual Indicator
   ============================================ */
.all-mode .layout-grid,
.all-mode .layout-gallery {
    background: linear-gradient(135deg, var(--bg-tertiary) 0%, transparent 100%);
    border-radius: var(--radius-xl);
    padding: var(--space-6);
}

/* ============================================
   Responsive Adjustments
   ============================================ */
@media (max-width: 1200px) {
    .layout-grid,
    .skeleton-grid {
        grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
        gap: var(--space-4);
        padding: var(--space-5);
    }
    
    .layout-gallery {
        columns: 3 220px;
    }
}

@media (max-width: 992px) {
    .header-controls {
        left: 40px;
        right: 40px;
        padding: var(--space-4);
    }
    
    .layout-grid,
    .skeleton-grid {
        grid-template-columns: repeat(auto-fill, minmax(180px, 1fr));
    }
    
    .layout-gallery {
        columns: 2 200px;
    }
}

@media (max-width: 768px) {
    .layout-grid,
    .skeleton-grid {
        grid-template-columns: repeat(auto-fill, minmax(160px, 1fr));
        gap: var(--space-3);
        padding: var(--space-4);
    }
    
    .layout-gallery {
        columns: 2 160px;
        column-gap: var(--space-3);
        padding: var(--space-4);
    }
    
    .refresh-btn {
        width: 48px;
        height: 48px;
        bottom: 90px;
        right: var(--space-4);
    }
}

@media (max-width: 480px) {
    .layout-grid,
    .skeleton-grid {
        grid-template-columns: repeat(2, 1fr);
        gap: var(--space-3);
    }
    
    .layout-gallery {
        columns: 1 100%;
    }
    
    .search-section {
        flex-direction: column;
        gap: var(--space-3);
    }
    
    .view-mode-toggle {
        width: 100%;
        height: 40px;
    }
}
</style>
