<script setup lang="ts">
import { computed, ref, watch } from 'vue'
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
import { useSelection } from '../composables/motion'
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
const vNav = useSelection(':scope > [aria-current]')
const vFolder = useSelection('.row:not([inert]) .folder[aria-current]')
watch(
  () => props.open,
  (open) => {
    const root = tree.value
    if (!root || !root.contains(document.activeElement)) return
    if (!open && innerWidth < 960)
      document.querySelector<HTMLElement>('main > .mobile')?.focus()
    else if (document.activeElement?.closest('.tree,.rail-folder'))
      root.querySelector<HTMLElement>('.brand')?.focus()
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
// Blurring a wrapped path on mousedown can move the next row out from
// under the pointer before mouseup. Transfer focus only on a completed click.
function keepPathUntilClick(event: MouseEvent) {
  if (!document.activeElement?.matches('.folder:focus-visible')) return
  const button = (event.target as Element).closest('button')
  if (!button) return
  if (event.type === 'mousedown') event.preventDefault()
  else button.focus({ preventScroll: true })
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
  tree.value
    ?.querySelectorAll<HTMLButtonElement>(
      '.row:not(.branch-leave-active) .folder',
    )
    [j]?.focus()
}
</script>
<template>
  <aside
    v-nav="[page, filters.folder, open].join('|')"
    ref="tree"
    :class="{ open }"
  >
    <span class="plate" />
    <button
      :aria-expanded="open"
      :aria-label="open ? '折叠侧栏' : '展开侧栏'"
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
      :aria-label="name"
      @click="emit('navigate', name)"
    >
      <component :is="icon" />
      <span class="navlabel">{{ name }}</span>
    </button>
    <div
      class="tree"
      v-if="open"
      v-folder="[filters.folder, visible]"
      @mousedown.left="keepPathUntilClick"
      @click.capture="keepPathUntilClick"
    >
      <span class="plate" />
      <p class="muted">文件夹</p>
      <TransitionGroup
        name="branch"
        @before-leave="(el) => ((el as HTMLElement).inert = true)"
        ><div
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
            :class="{ nested: n.depth > 0 }"
            :title="n.path"
            :aria-label="n.path + ' · ' + n.count"
            :aria-current="filters.folder === n.path ? 'page' : undefined"
            @keydown="key($event, i)"
            @click="emit('navigate', '全部 LoRA', n.path)"
          >
            <Folder />
            <span class="cut">{{ n.name }}</span>
            <span class="folder-path">{{ n.path }}</span>
            <small>{{ n.count }}</small>
          </button>
        </div></TransitionGroup
      >
    </div>
    <button v-else class="rail-folder" title="文件夹" @click="emit('toggle')">
      <Folders />
    </button>
    <button
      class="settings"
      :aria-current="page === '设置' ? 'page' : undefined"
      title="设置"
      aria-label="设置"
      @click="emit('navigate', '设置')"
    >
      <Settings />
      <span class="navlabel">设置</span>
    </button>
  </aside>
</template>
