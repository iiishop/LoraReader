<script setup lang="ts">
import { ref, shallowRef, onBeforeUnmount, nextTick, watch } from 'vue'
import { FolderOpen, RefreshCw, Menu } from 'lucide-vue-next'
import {
  leaveDetail,
  leave,
  useFlight,
  capture,
  stopFlight,
} from './composables/motion'
import Diagnostics from './views/Diagnostics.vue'
import Recipes from './views/Recipes.vue'
import Gallery from './views/Gallery.vue'
import Detail from './views/Detail.vue'
import Layer from './components/Layer.vue'
import Sidebar from './components/Sidebar.vue'
import Toast from './components/Toast.vue'
import {
  assets,
  settings,
  library,
  busy,
  problem,
  notices,
  page,
  filters,
  query,
  reset,
  notify,
  scan,
} from './stores/library'
import { request, type Asset } from './api'
const detail = ref<InstanceType<typeof Detail>>()
const selection = shallowRef<{
  asset: Asset
  repair?: string
  initial: number
  origin: HTMLImageElement | null
  card?: HTMLElement
}>()
const diagnostics = ref<InstanceType<typeof Diagnostics>>()
const gallery = ref<InstanceType<typeof Gallery>>(),
  path = ref(''),
  picking = ref(false)
const wide = matchMedia('(min-width:1200px)'),
  expanded = ref(wide.matches)
function resize() {
  expanded.value = wide.matches
}
wide.addEventListener('change', resize)
watch(library, () => {
  stopFlight()
  selection.value = undefined
  path.value = ''
})
function navigate(name: string, folder = '') {
  if (name === '全部 LoRA' || name === '常用热度') {
    filters.folder = folder
    if (name === '常用热度') {
      filters.sort = 'global_clicks'
      filters.asc = false
    } else if (page.value === '常用热度') {
      filters.sort = 'mtime_ns'
      filters.asc = false
    }
  }
  if (name !== '全部 LoRA' && name !== '常用热度') filters.folder = ''
  page.value = name
  if (!wide.matches) expanded.value = false
}
async function pick() {
  picking.value = true
  try {
    const result = await request<{ path: string }>('select-folder')
    if (result.path) {
      path.value = result.path
      await scan(false, path.value)
    }
  } catch {
    problem.value = '未能选择文件夹，请检查目录权限'
  } finally {
    picking.value = false
  }
}
function open(
  a: Asset,
  i: number,
  origin: HTMLImageElement | null,
  card?: HTMLElement,
) {
  if (busy.value || selection.value) return
  selection.value = { asset: a, initial: i, origin, card }
  const scope = library.value
  request<{ global_clicks: number }>('lora-click', scope, {
    lora_name: a.name,
    search_term: filters.q,
  })
    .then(({ global_clicks }) => {
      if (scope !== library.value) return
      // Keep the current ordering until the next query. The catalog stores raw rows.
      for (const item of assets.value)
        if (item.name === a.name)
          item.global_clicks = Math.max(item.global_clicks, global_clicks)
    })
    .catch(() => {})
}
async function lookup(target: Asset | string) {
  if (typeof target !== 'string') {
    const asset = assets.value.find((a) => a.rel_path === target.rel_path)
    if (!asset || busy.value) {
      notify('模型列表已变化，请重新查找')
      return
    }
    selection.value = undefined
    open(asset, 0, null)
    await nextTick()
    const panel = document.querySelector<HTMLElement>('.model-detail[open]')
    panel?.scrollTo(0, 0)
    panel?.querySelector<HTMLButtonElement>('.close-detail')?.focus()
    return
  }
  selection.value = undefined
  reset()
  navigate('全部 LoRA')
  query.value = filters.q = target
  await nextTick()
  document.querySelector<HTMLInputElement>('input[type=search]')?.focus()
}
const flight = useFlight()
let returning: Promise<HTMLElement | undefined> | undefined
function close(index: number, shot?: ReturnType<typeof capture>) {
  if (!selection.value) return
  returning = restore(index, shot)
}
async function retire(el: Element, done: () => void) {
  const target = returning
  returning = undefined
  let card: HTMLElement | undefined
  try {
    card = await target
  } finally {
    leaveDetail(el as HTMLElement, done, card)
  }
}
async function restore(index: number, shot?: ReturnType<typeof capture>) {
  const scope = library.value
  const asset = selection.value!.asset
  selection.value = undefined
  await nextTick()
  if (diagnostics.value) {
    diagnostics.value.restore()
    return
  }
  if (selection.value || library.value !== scope) return
  const target = await gallery.value?.restore(asset, index, shot)
  if (
    !selection.value &&
    library.value === scope &&
    target &&
    shot?.key === target.url
  ) {
    flight.fly(shot, target.image, 0.2, target.fit)
    return target.image.closest<HTMLElement>('.card') ?? undefined
  }
}
function keys(e: KeyboardEvent) {
  if (
    e.isComposing ||
    selection.value ||
    document.querySelector('dialog[open]')
  )
    return
  if (e.key === 'Escape' && !wide.matches) expanded.value = false
  if (!library.value) return
  if (!e.ctrlKey && !e.metaKey) return
  if (e.key.toLowerCase() === 'b') {
    e.preventDefault()
    expanded.value = !expanded.value
  }
  if (e.key.toLowerCase() === 'k') {
    e.preventDefault()
    document.querySelector<HTMLInputElement>('input[type=search]')?.focus()
  }
}
window.addEventListener('keydown', keys)
onBeforeUnmount(() => {
  window.removeEventListener('keydown', keys)
  wide.removeEventListener('change', resize)
})
scan()
</script>
<template>
  <div class="shell" @dragover.prevent @drop.prevent>
    <div v-if="library && expanded" class="shade" @click="expanded = false" />
    <Sidebar
      v-if="library"
      :open="expanded"
      @toggle="expanded = !expanded"
      @navigate="navigate"
    />
    <main>
      <button
        v-if="library"
        class="mobile"
        title="展开侧栏"
        @click="expanded = true"
      >
        <Menu />
        菜单
      </button>
      <div v-if="busy" class="banner" role="status">
        {{ busy }}
        <span v-if="assets.length">· 更新中</span>
      </div>
      <div v-if="problem" class="banner danger" role="alert">
        {{ problem }}
        <button @click="scan()">重试</button>
        <button @click="page = '设置'">重新选择</button>
      </div>
      <div v-if="!library || page === '设置'" class="center">
        <section class="setup">
          <FolderOpen />
          <h1>{{ library ? '设置' : '选择 LoRA 文件夹' }}</h1>
          <p v-if="library">
            当前目录 ·
            <code>{{ settings.lora_path }}</code>
          </p>
          <p>扫描此文件夹及子目录中的 .safetensors 文件</p>
          <form v-if="!settings.desktop" @submit.prevent="scan(false, path)">
            <label>
              本机路径
              <input
                v-model="path"
                required
                placeholder="输入文件夹的绝对路径"
              />
            </label>
            <button class="primary" :disabled="!!busy || !path">
              {{ library ? '切换目录' : '开始扫描' }}
            </button>
          </form>
          <button
            v-else
            class="primary"
            :disabled="!!busy || picking"
            @click="pick"
          >
            {{ library ? '切换目录' : '选择 LoRA 文件夹' }}
          </button>
          <button v-if="library" :disabled="!!busy" @click="scan(true)">
            <RefreshCw />
            强制重扫
          </button>
        </section>
      </div>
      <Recipes v-else-if="page === '组合配方'" :key="library" />
      <Diagnostics
        v-else-if="page === '库体检'"
        ref="diagnostics"
        :key="library"
        @repair="
          (asset, repair) =>
            (selection = { asset, repair, initial: 0, origin: null })
        "
      />
      <Gallery
        v-if="library"
        v-show="page === '全部 LoRA' || page === '常用热度'"
        ref="gallery"
        :key="library"
        :covered="!!selection"
        @open="open"
      />
    </main>
    <Transition :css="false" @leave="retire">
      <Layer
        v-if="selection"
        kind="model-detail"
        class="drawer"
        :anchor="selection.card"
        :label="selection.asset.base_name"
        @close="detail?.close()"
        @keydown="detail?.key($event)"
      >
        <Detail
          ref="detail"
          :key="selection.asset.rel_path"
          @lookup="lookup"
          :asset="selection.asset"
          :initial="selection.initial"
          :origin="selection.origin"
          :repair="selection.repair"
          @close="close"
        />
      </Layer>
    </Transition>
    <div class="notices" role="status">
      <TransitionGroup :css="false" @leave="leave">
        <Toast
          v-for="n in notices"
          :key="n.id"
          @dismiss="notices = notices.filter((x) => x !== n)"
        >
          {{ n.text }}
        </Toast>
      </TransitionGroup>
    </div>
  </div>
</template>
