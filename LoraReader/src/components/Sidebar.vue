<script setup lang="ts">
import { computed, ref, watch, nextTick } from 'vue'
import {
  PanelLeft,
  Folder,
  ChevronRight,
  Layers,
  LayoutGrid,
  Flame,
  HeartPulse,
  Settings,
  Folders,
} from 'lucide-vue-next'
import { assets, folders, page, filters, library } from '../stores/library'
import { motion } from '../composables/motion'
const props = defineProps<{ open: boolean }>()
const emit = defineEmits<{
  toggle: []
  navigate: [name: string, path?: string]
}>()
const nav = [
  ['全部 LoRA', LayoutGrid],
  ['常用热度', Flame],
  ['组合配方', Layers],
  ['库体检', HeartPulse],
] as const
const tree = ref<HTMLElement>(),
  expanded = ref(new Set<string>())
watch(library, () => expanded.value.clear())
watch(
  () => props.open,
  (open) => {
    if (!open && tree.value && innerWidth >= 960)
      motion(tree.value, { opacity: 0.65 }, 0.18)
    if (open)
      nextTick(() =>
        tree.value
          ?.querySelectorAll('.navlabel')
          .forEach((el) => motion(el, { x: -8, opacity: 0 }, 0.22)),
      )
  },
)
const nodes = computed(() => {
  const counts = new Map<string, number>()
  for (const a of assets.value) {
    let path = a.relative_path
    while (path) {
      counts.set(path, (counts.get(path) || 0) + 1)
      if (!filters.recursive) break
      path = path.split('/').slice(0, -1).join('/')
    }
  }
  const parents = new Set(
    folders.value.map((f) => f.split('/').slice(0, -1).join('/')),
  )
  return folders.value
    .filter(Boolean)
    .sort((a, b) => a.localeCompare(b))
    .map((path) => {
      const parts = path.split('/'),
        name = parts.pop()!
      return {
        name,
        path,
        depth: parts.length,
        parent: parts.join('/'),
        branch: parents.has(path),
        count: counts.get(path) || 0,
      }
    })
})
const visible = computed(() =>
  nodes.value.filter((n) =>
    n.path
      .split('/')
      .slice(0, -1)
      .every((_, i) =>
        expanded.value.has(
          n.path
            .split('/')
            .slice(0, i + 1)
            .join('/'),
        ),
      ),
  ),
)
function toggle(path: string) {
  if (!expanded.value.delete(path)) expanded.value.add(path)
}
function key(e: KeyboardEvent, i: number) {
  const n = visible.value[i]
  if (!e.key.startsWith('Arrow')) return
  e.preventDefault()
  if (e.key === 'ArrowRight' && n.branch && !expanded.value.has(n.path))
    return toggle(n.path)
  if (e.key === 'ArrowLeft' && expanded.value.has(n.path)) return toggle(n.path)
  const j =
    e.key === 'ArrowLeft'
      ? visible.value.findIndex((v) => v.path === n.parent)
      : i + (e.key === 'ArrowUp' ? -1 : 1)
  tree.value?.querySelectorAll<HTMLButtonElement>('.folder')[j]?.focus()
}
</script>
<template>
  <aside ref="tree" :class="{ open }">
    <button
      class="brand"
      :title="open ? '折叠侧栏' : '展开侧栏'"
      @click="emit('toggle')"
    >
      <PanelLeft />
      <strong class="navlabel">LoraReader</strong>
    </button>
    <button
      v-for="[name, icon] in nav"
      :key="name"
      :aria-current="page === name && !filters.folder ? 'page' : undefined"
      :title="name"
      @click="emit('navigate', name)"
    >
      <component :is="icon" />
      <span class="navlabel">{{ name }}</span>
    </button>
    <div class="tree" v-if="open">
      <p class="muted">文件夹</p>
      <div
        v-for="(n, i) in visible"
        :key="n.path"
        class="row"
        :style="{ paddingLeft: n.depth * 16 + 'px' }"
      >
        <button
          v-if="n.branch"
          :aria-expanded="expanded.has(n.path)"
          :aria-label="'展开 ' + n.name"
          @click="toggle(n.path)"
        >
          <ChevronRight />
        </button>
        <span v-else class="indent" />
        <button
          class="folder"
          :title="n.path"
          :aria-current="filters.folder === n.path ? 'page' : undefined"
          @keydown="key($event, i)"
          @click="emit('navigate', '全部 LoRA', n.path)"
        >
          <Folder />
          <span class="cut">{{ n.name }}</span>
          <small>{{ n.count }}</small>
        </button>
      </div>
    </div>
    <button v-else title="文件夹" @click="emit('toggle')"><Folders /></button>
    <button class="settings" title="设置" @click="emit('navigate', '设置')">
      <Settings />
      <span class="navlabel">设置</span>
    </button>
  </aside>
</template>
