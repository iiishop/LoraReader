<script setup>
import { ref, onMounted } from 'vue';

const folders = ref([]);
const error = ref('');
const isExpanded = ref(true);
const currentPath = ref('/');
const canGoBack = ref(false);
const emit = defineEmits(['path-change', 'expand-change', 'view-mode-change']); // 添加新的事件
const dragOverFolder = ref(null);
const showAllLoras = ref(false);

// 添加props
const props = defineProps({
    initialPath: {  // 添加 initialPath prop
        type: String,
        default: '/'
    }
});

function toggleSidebar() {
    isExpanded.value = !isExpanded.value;
    emit('expand-change', isExpanded.value);
}

function toggleViewMode() {
    showAllLoras.value = !showAllLoras.value;
    emit('view-mode-change', showAllLoras.value);
}

async function loadFolders(path = '') {
    try {
        const response = await fetch(`http://localhost:5000/folders?path=${encodeURIComponent(path)}`);
        const data = await response.json();
        
        if (data.error) {
            error.value = data.error;
        } else {
            folders.value = data.folders;
            currentPath.value = data.current_path;
            canGoBack.value = data.can_go_back;
            emit('path-change', data.current_path);  // 添加事件发送
        }
    } catch (err) {
        error.value = '加载失败';
        console.error('Error loading folders:', err);
    }
}

function enterFolder(folderName) {
    const newPath = currentPath.value === '/' 
        ? folderName 
        : `${currentPath.value}/${folderName}`;
    loadFolders(newPath);
}

function goBack() {
    const parentPath = currentPath.value.split('/').slice(0, -1).join('/');
    loadFolders(parentPath);
}

// 修改 onMounted
onMounted(() => {
    if (props.initialPath !== '/') {
        loadFolders(props.initialPath);
    } else {
        loadFolders();
    }
});

// 添加拖拽处理函数
async function handleDrop(event, targetFolder) {
    event.preventDefault();
    dragOverFolder.value = null; // 清除拖拽状态
    
    try {
        const data = JSON.parse(event.dataTransfer.getData('application/json'));
        if (data.type !== 'lora') return;

        const sourcePath = data.sourcePath || '';
        const targetPath = targetFolder === '..' ? 
            currentPath.value.split('/').slice(0, -1).join('/') : 
            currentPath.value === '/' ? targetFolder : `${currentPath.value}/${targetFolder}`;

        console.log('Moving LoRA:', {
            sourcePath,
            targetPath,
            loraName: data.data.base_name
        });

        const response = await fetch('http://localhost:5000/move-lora', {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify({
                sourcePath,
                targetPath,
                loraName: data.data.base_name
            })
        });

        const result = await response.json();
        
        if (!response.ok) {
            throw new Error(result.error || '移动失败');
        }

        // 发出事件通知父组件刷新当前路径的内容
        emit('path-change', currentPath.value);
        
        // 如果成功，显示成功消息
        alert('文件移动成功！');

        // 成功后添加一个动画效果
        const targetElement = event.currentTarget;
        targetElement.classList.add('drop-success');
        setTimeout(() => {
            targetElement.classList.remove('drop-success');
        }, 1000);
        
        // 通知父组件刷新
        emit('path-change', currentPath.value);
    } catch (error) {
        // 错误时添加动画效果
        const targetElement = event.currentTarget;
        targetElement.classList.add('drop-error');
        setTimeout(() => {
            targetElement.classList.remove('drop-error');
        }, 1000);
        
        console.error('移动文件失败:', error);
        alert(error.message || '移动文件失败');
    }
}

function handleDragOver(event) {
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
}

function handleDragEnter(folder) {
    dragOverFolder.value = folder;
}

function handleDragLeave(e) {
    // 只有当鼠标真正离开元素（而不是进入子元素）时才清除状态
    if (!e.currentTarget.contains(e.relatedTarget)) {
        dragOverFolder.value = null;
    }
}
</script>

<template>
    <div class="folder-list" :class="{ 'collapsed': !isExpanded }">
        <button class="toggle-btn" @click="toggleSidebar">
            {{ isExpanded ? '◀' : '▶' }}
        </button>
        <div class="content" v-show="isExpanded">
            <!-- 添加新的按钮 -->
            <div class="view-mode-toggle">
                <button 
                    class="view-all-btn" 
                    :class="{ active: showAllLoras }"
                    @click="toggleViewMode"
                >
                    {{ showAllLoras ? '返回文件夹视图' : '查看所有 Lora' }}
                </button>
            </div>
            
            <!-- 现有的文件夹列表，在全局视图下隐藏 -->
            <template v-if="!showAllLoras">
                <h2>文件夹列表</h2>
                <div v-if="error" class="error">
                    {{ error }}
                </div>
                <div v-else class="folders">
                    <div v-if="canGoBack" 
                         class="folder-item back-item"
                         :class="{ 'drag-over': dragOverFolder === '..' }"
                         @click="goBack"
                         @dragover.prevent="handleDragOver"
                         @dragenter="handleDragEnter('..')"
                         @dragleave="handleDragLeave"
                         @drop="handleDrop($event, '..')">
                        <span class="folder-icon">↩</span>
                        返回上一级
                        <div class="drop-indicator" v-if="dragOverFolder === '..'">
                            <span class="arrow">⬆</span>
                            <span class="text">移动到上一级</span>
                        </div>
                    </div>
                    <div v-for="folder in folders" 
                         :key="folder" 
                         class="folder-item"
                         :class="{ 'drag-over': dragOverFolder === folder }"
                         @click="enterFolder(folder)"
                         @dragover.prevent="handleDragOver"
                         @dragenter="handleDragEnter(folder)"
                         @dragleave="handleDragLeave"
                         @drop="handleDrop($event, folder)">
                        <span class="folder-icon">📁</span>
                        {{ folder }}
                        <div class="drop-indicator" v-if="dragOverFolder === folder">
                            <span class="arrow">➜</span>
                            <span class="text">移动到此文件夹</span>
                        </div>
                    </div>
                </div>
                <div class="current-path">
                    当前路径: {{ currentPath }}
                </div>
            </template>
        </div>
    </div>
</template>

<style scoped>
/* ============================================
   FolderList - 有机现代风格
   使用 Design System 变量
   ============================================ */

.folder-list {
    position: fixed;
    left: 0;
    top: 0;
    bottom: 6rem;
    background: linear-gradient(180deg, var(--bg-secondary) 0%, var(--bg-primary) 100%);
    width: 300px;
    box-shadow: 2px 0 8px rgba(45, 52, 54, 0.06);
    transition: width var(--duration-normal) var(--ease-default);
    overflow-x: hidden;
    display: flex;
    border-right: 1px solid var(--border-light);
}

.folder-list.collapsed {
    width: 40px;
}

.toggle-btn {
    position: absolute;
    right: 0;
    top: 50%;
    transform: translateY(-50%);
    background: var(--accent-primary);
    color: var(--text-inverse);
    border: none;
    width: 28px;
    height: 48px;
    cursor: pointer;
    z-index: 2;
    border-radius: 0 var(--radius-md) var(--radius-md) 0;
    padding: 0;
    font-size: var(--text-xs);
    transition: all var(--duration-fast) var(--ease-default);
    box-shadow: var(--shadow-sm);
}

.toggle-btn:hover {
    background: var(--accent-hover);
    width: 32px;
}

.content {
    flex: 1;
    padding: var(--space-5);
    overflow-y: auto;
    min-width: 280px;
}

/* View Mode Toggle */
.view-mode-toggle {
    margin-bottom: var(--space-5);
    padding: var(--space-3);
    background: var(--bg-tertiary);
    border-radius: var(--radius-lg);
    border: 1px solid var(--border-light);
}

.view-all-btn {
    width: 100%;
    padding: var(--space-3) var(--space-4);
    border: 1px solid var(--border-light);
    border-radius: var(--radius-md);
    background: var(--bg-secondary);
    color: var(--accent-primary);
    font-weight: var(--font-medium);
    font-size: var(--text-sm);
    cursor: pointer;
    transition: all var(--duration-fast) var(--ease-default);
    box-shadow: var(--shadow-sm);
}

.view-all-btn:hover {
    background: var(--accent-light);
    border-color: var(--accent-primary);
    transform: translateY(-1px);
    box-shadow: var(--shadow-md);
}

.view-all-btn.active {
    background: var(--accent-primary);
    border-color: var(--accent-primary);
    color: var(--text-inverse);
    box-shadow: var(--shadow-md);
}

/* Section Title */
h2 {
    font-family: var(--font-display);
    font-size: var(--text-xl);
    font-weight: var(--font-normal);
    color: var(--text-primary);
    margin-bottom: var(--space-4);
    padding-bottom: var(--space-3);
    border-bottom: 1px solid var(--divider);
}

/* Folder List */
.folders {
    display: flex;
    flex-direction: column;
    gap: var(--space-2);
    margin-bottom: var(--space-16);
}

.folder-item {
    display: flex;
    align-items: center;
    gap: var(--space-3);
    padding: var(--space-3) var(--space-4);
    background: var(--bg-secondary);
    border-radius: var(--radius-md);
    border: 1px solid transparent;
    cursor: pointer;
    position: relative;
    transition: all var(--duration-fast) var(--ease-default);
    font-size: var(--text-sm);
    color: var(--text-primary);
}

.folder-item:hover {
    background: var(--bg-tertiary);
    transform: translateX(6px);
    border-color: var(--border-light);
}

.folder-item.back-item {
    background: linear-gradient(135deg, var(--bg-tertiary), var(--bg-hover));
    border: 1px solid var(--border-light);
}

.folder-item.back-item:hover {
    background: linear-gradient(135deg, var(--bg-hover), var(--bg-tertiary));
    border-color: var(--border-medium);
}

/* Drag & Drop States */
.folder-item.drag-over {
    transform: scale(1.02) translateX(12px);
    background: var(--accent-light);
    border: 2px dashed var(--accent-primary);
    box-shadow: 0 0 20px rgba(224, 122, 95, 0.2);
}

.drop-success {
    animation: successPulse 0.8s ease;
}

.drop-error {
    animation: errorShake 0.5s ease;
}

.drop-indicator {
    position: absolute;
    right: var(--space-3);
    display: flex;
    align-items: center;
    gap: var(--space-2);
    color: var(--accent-primary);
    font-size: var(--text-sm);
    font-weight: var(--font-medium);
    animation: fadeInRight 0.3s var(--ease-out);
    pointer-events: none;
}

@keyframes fadeInRight {
    from {
        opacity: 0;
        transform: translateX(-8px);
    }
    to {
        opacity: 1;
        transform: translateX(0);
    }
}

@keyframes successPulse {
    0% { background: var(--bg-secondary); }
    50% { background: rgba(39, 174, 96, 0.15); }
    100% { background: var(--bg-secondary); }
}

@keyframes errorShake {
    0%, 100% { transform: translateX(0); }
    25% { transform: translateX(-4px); }
    75% { transform: translateX(4px); }
}

/* Folder Icons */
.folder-icon {
    font-size: var(--text-lg);
    opacity: 0.8;
}

/* Error State */
.error {
    padding: var(--space-4);
    background: linear-gradient(135deg, rgba(231, 76, 60, 0.1), rgba(231, 76, 60, 0.05));
    border: 1px solid rgba(231, 76, 60, 0.2);
    border-radius: var(--radius-lg);
    color: var(--error);
    font-size: var(--text-sm);
    text-align: center;
    margin-top: var(--space-4);
}

/* Current Path */
.current-path {
    position: absolute;
    bottom: 0;
    left: 0;
    right: 0;
    padding: var(--space-4) var(--space-5);
    background: var(--bg-secondary);
    border-top: 1px solid var(--border-light);
    font-size: var(--text-xs);
    color: var(--text-muted);
    word-break: break-all;
    font-family: var(--font-mono);
}

/* Scrollbar Styling */
.content::-webkit-scrollbar {
    width: 6px;
}

.content::-webkit-scrollbar-track {
    background: transparent;
}

.content::-webkit-scrollbar-thumb {
    background: var(--border-medium);
    border-radius: var(--radius-full);
}

.content::-webkit-scrollbar-thumb:hover {
    background: var(--text-muted);
}
</style>
