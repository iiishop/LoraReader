<script setup>
const props = defineProps({
    currentModule: {
        type: String,
        required: true
    }
});

const emit = defineEmits(['module-change']);

const menuItems = [
    { id: 'lora', icon: '📚', label: 'Lora 预览' },
    { id: 'combination', icon: '🔗', label: 'Lora 组合' },
    { id: 'settings', icon: '⚙️', label: '设置' }
];
</script>

<template>
    <div class="navigation-menu">
        <div class="menu-items">
            <button
                v-for="item in menuItems"
                :key="item.id"
                class="menu-item"
                :class="{ active: currentModule === item.id }"
                @click="emit('module-change', item.id)"
            >
                <span class="icon">{{ item.icon }}</span>
                <span class="label">{{ item.label }}</span>
            </button>
        </div>
    </div>
</template>

<style scoped>
/* ============================================
   NavigationMenu - 有机现代风格
   ============================================ */

.navigation-menu {
    position: fixed;
    bottom: 0;
    left: 0;
    right: 0;
    background: var(--bg-secondary);
    padding: var(--space-3) var(--space-4);
    box-shadow: 0 -4px 20px rgba(45, 52, 54, 0.08);
    z-index: var(--z-fixed);
    border-top: 1px solid var(--border-light);
}

.menu-items {
    display: flex;
    justify-content: center;
    gap: var(--space-6);
    max-width: 500px;
    margin: 0 auto;
}

.menu-item {
    display: flex;
    flex-direction: column;
    align-items: center;
    padding: var(--space-3) var(--space-5);
    border: none;
    background: none;
    cursor: pointer;
    transition: all var(--duration-fast) var(--ease-default);
    border-radius: var(--radius-lg);
    color: var(--text-secondary);
    min-width: 80px;
}

.menu-item:hover {
    background: var(--bg-tertiary);
    color: var(--text-primary);
    transform: translateY(-2px);
}

.menu-item.active {
    background: var(--accent-primary);
    color: var(--text-inverse);
    box-shadow: var(--shadow-sm);
}

.menu-item.active:hover {
    background: var(--accent-hover);
}

.icon {
    font-size: var(--text-xl);
    margin-bottom: var(--space-1);
    transition: transform var(--duration-fast) var(--ease-spring);
}

.menu-item:hover .icon {
    transform: scale(1.1);
}

.menu-item.active .icon {
    transform: scale(1.15);
}

.label {
    font-size: var(--text-xs);
    font-weight: var(--font-medium);
}

@media (max-width: 480px) {
    .menu-items {
        gap: var(--space-2);
    }

    .menu-item {
        padding: var(--space-2) var(--space-3);
        min-width: 60px;
    }

    .icon {
        font-size: var(--text-lg);
    }

    .label {
        font-size: 10px;
    }
}
</style>
