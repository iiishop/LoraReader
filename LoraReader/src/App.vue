<script setup lang="ts">
import {
  computed,
  ref,
  shallowRef,
  onBeforeUnmount,
  nextTick,
  watch,
} from 'vue'
import { FolderOpen, RefreshCw, Menu, Loader } from 'lucide-vue-next'
import {
  holdReturn,
  leaveDetail,
  detailReturnDuration,
  type CardOrigin,
  vReflow,
  exitAt,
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
  scopeUncertain,
  protectedDraft,
  settings,
  library,
  busy,
  scanAction,
  scanState,
  retryScan,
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
  origin: CardOrigin | null
}>()
const diagnostics = ref<InstanceType<typeof Diagnostics>>()
const gallery = ref<InstanceType<typeof Gallery>>(),
  path = ref(''),
  picking = ref(false)
const fadeNotice = exitAt(8, 0.16)
function dismiss(el: Element, done: () => void) {
  if (el.getAttribute('data-kind') !== 'scan-complete')
    return fadeNotice(el, done)
  if (scanState.active) return done()
  // Manual dismissal may already be fading out when a new scan starts.
  const stop = watch(
    () => scanState.active,
    (active) => {
      if (active) el.setAttribute('hidden', '')
    },
  )
  fadeNotice(el, () => {
    stop()
    done()
  })
}
const mobile = matchMedia('(max-width:959px)')
const spacious = matchMedia('(min-width:1400px)')
const wide = matchMedia('(min-width:1200px)'),
  desktop = ref(wide.matches),
  narrow = ref(mobile.matches),
  expanded = ref(wide.matches)
watch([narrow, notices], ([compact, items]) => {
  if (compact && items.length > 1) notices.value = items.slice(-1)
})
const overlay = computed(
  () => !!library.value && !desktop.value && expanded.value,
)
const menuButton = ref<HTMLButtonElement>()
let source: HTMLElement | null = null
function toggleSidebar() {
  if (!expanded.value && !desktop.value)
    source =
      document.activeElement === document.body
        ? null
        : (document.activeElement as HTMLElement)
  expanded.value = !expanded.value
}
function focusToggle() {
  document.querySelector<HTMLElement>('aside .brand')?.focus()
}
watch(
  overlay,
  (open) => {
    // The child's v-show hook must commit before the button can take focus.
    if (open)
      nextTick(() => {
        if (overlay.value) focusToggle()
      })
    else {
      if (source?.isConnected && source.getClientRects().length) source.focus()
      else if (narrow.value) menuButton.value?.focus()
      else focusToggle()
      source = null
    }
  },
  { flush: 'post' },
)
function snap() {
  const rail = document.querySelector('aside')
  rail?.setAttribute('data-snap', '')
  nextTick(() => {
    rail?.getBoundingClientRect()
    rail?.removeAttribute('data-snap')
  })
}
function resize() {
  // Vue owns visibility on both sides of this breakpoint. CSS display:none
  // would blur the outgoing control before matchMedia can inspect focus.
  const active = document.activeElement
  const transfer = mobile.matches
    ? active?.closest('aside')
    : active === menuButton.value
  narrow.value = mobile.matches
  desktop.value = wide.matches
  expanded.value = desktop.value
  snap()
  if (transfer)
    nextTick(() => {
      if (narrow.value) menuButton.value?.focus()
      else focusToggle()
    })
}
spacious.addEventListener('change', snap)
wide.addEventListener('change', resize)
mobile.addEventListener('change', resize)
watch([scopeUncertain, protectedDraft], ([invalid, protectedEdit]) => {
  if (!invalid) return
  stopFlight()
  returning = undefined
  if (!protectedEdit) selection.value = undefined
})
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
const picker = ref<HTMLButtonElement>()
const pickFailed = ref(false)
watch(busy, (value) => {
  if (value) pickFailed.value = false
})
async function reselect() {
  page.value = '设置'
  await nextTick()
  if (picker.value) picker.value.focus()
  else document.querySelector<HTMLInputElement>('.setup input')?.select()
}
async function pick() {
  if (picking.value) return
  picking.value = true
  try {
    const result = await request<{ path: string }>('select-folder')
    if (result.path) {
      path.value = result.path
      await scan(false, path.value)
    }
  } catch {
    pickFailed.value = true
    problem.value =
      '未能选择文件夹，请检查目录权限' +
      (assets.value.length ? ' · 仍显示上次扫描结果' : '')
  } finally {
    picking.value = false
    await nextTick()
    picker.value?.focus()
  }
}
function open(a: Asset, i: number, origin: CardOrigin | null) {
  if (scopeUncertain.value || selection.value) return
  selection.value = { asset: a, initial: i, origin }
  const scope = library.value
  request<{ global_clicks: number }>('lora-click', scope, {
    lora_name: a.name,
    search_term: filters.q,
  })
    .then(({ global_clicks }) => {
      if (scopeUncertain.value || scope !== library.value) return
      // Keep the current ordering until the next query. The catalog stores raw rows.
      for (const item of assets.value)
        if (item.name === a.name)
          item.global_clicks = Math.max(item.global_clicks, global_clicks)
    })
    .catch(() => {})
}
async function lookup(target: Asset | string) {
  if (scopeUncertain.value) return
  if (typeof target !== 'string') {
    const asset = assets.value.find((a) => a.rel_path === target.rel_path)
    if (!asset) {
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
  if (scopeUncertain.value) {
    selection.value = undefined
    return
  }
  const release = holdReturn(shot)
  returning = restore(index, shot).finally(release)
}
async function retire(el: Element, done: () => void) {
  const target = returning
  returning = undefined
  let card: HTMLElement | undefined
  try {
    card = await target
  } finally {
    if (scopeUncertain.value) done()
    else leaveDetail(el as HTMLElement, done, card)
  }
}
async function restore(index: number, shot?: ReturnType<typeof capture>) {
  const scope = library.value
  const asset = selection.value!.asset
  selection.value = undefined
  await nextTick()
  if (scopeUncertain.value) return
  if (diagnostics.value) {
    diagnostics.value.restore()
    return
  }
  if (selection.value || library.value !== scope) return
  const target = await gallery.value?.restore(asset, index, shot)
  if (
    !scopeUncertain.value &&
    !selection.value &&
    library.value === scope &&
    target
  ) {
    if (shot && target.image && shot.key === target.url)
      flight.fly(shot, target.image, detailReturnDuration(), target.fit, true)
    return target.card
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
  if (overlay.value && e.key === 'Tab') {
    const first = document.querySelector<HTMLElement>('aside .brand')
    const last = document.querySelector<HTMLElement>('aside .settings')
    if (document.activeElement === (e.shiftKey ? first : last)) {
      e.preventDefault()
      const target = e.shiftKey ? last : first
      target?.focus()
    }
  }
  if (!library.value) return
  if (!e.ctrlKey && !e.metaKey) return
  if (e.key.toLowerCase() === 'b') {
    e.preventDefault()
    toggleSidebar()
  }
  if (e.key.toLowerCase() === 'k') {
    e.preventDefault()
    document.querySelector<HTMLInputElement>('input[type=search]')?.focus()
  }
}
window.addEventListener('keydown', keys)
onBeforeUnmount(() => {
  window.removeEventListener('keydown', keys)
  spacious.removeEventListener('change', snap)
  wide.removeEventListener('change', resize)
  mobile.removeEventListener('change', resize)
})
scan()
</script>
<template>
  <div class="shell" @dragover.prevent @drop.prevent>
    <div v-if="library && expanded" class="shade" @click="expanded = false" />
    <Sidebar
      v-if="library"
      v-show="(!narrow || expanded) && !(scopeUncertain && protectedDraft)"
      :open="expanded"
      @toggle="toggleSidebar"
      @navigate="navigate"
    />
    <main :inert="overlay">
      <button
        v-if="library && narrow"
        ref="menuButton"
        class="mobile"
        title="展开侧栏"
        @click="toggleSidebar"
      >
        <Menu />
        菜单
      </button>
      <div v-if="busy && !library && !scanAction" class="banner" role="status">
        {{ busy }}
      </div>
      <div
        v-if="
          problem ||
          (scanAction === 'retry' &&
            (!library || page === '设置' || page === '组合配方'))
        "
        class="banner danger"
        :role="problem ? 'alert' : undefined"
      >
        {{ problem }}
        <button
          :disabled="picking || !!busy"
          @click="pickFailed ? pick() : retryScan()"
        >
          <Loader v-if="scanAction === 'retry'" class="scan-icon" />{{
            scanAction === 'retry' ? busy : '重试'
          }}
        </button>
        <button :disabled="picking" @click="reselect">重新选择</button>
      </div>
      <div
        v-if="(!library && (!busy || !!scanAction)) || page === '设置'"
        class="center"
      >
        <section class="setup">
          <FolderOpen />
          <h1>{{ library ? '设置' : '选择 LoRA 文件夹' }}</h1>
          <p v-if="library && !scopeUncertain">
            当前目录 ·
            <code>{{ settings.lora_path }}</code>
          </p>
          <p>扫描此文件夹及子目录中的 .safetensors 文件</p>
          <form v-if="!settings.desktop" @submit.prevent="scan(false, path)">
            <label>
              本机路径
              <input
                v-model="path"
                :disabled="
                  scanAction === 'path' && scanState.phase === 'switching'
                "
                required
                placeholder="输入文件夹的绝对路径"
              />
            </label>
            <button
              class="primary"
              :disabled="
                (scanAction === 'path' && scanState.phase === 'switching') ||
                !path
              "
            >
              <component
                :is="
                  scanAction === 'path' && scanState.phase === 'switching'
                    ? Loader
                    : FolderOpen
                "
                class="scan-icon"
              />
              {{
                scanAction === 'path' && scanState.phase === 'switching'
                  ? busy
                  : library
                    ? '切换目录'
                    : '开始扫描'
              }}
            </button>
          </form>
          <button
            v-else
            class="primary"
            :disabled="
              picking ||
              (scanAction === 'path' && scanState.phase === 'switching')
            "
            ref="picker"
            @click="pick"
          >
            <component
              :is="
                picking ||
                (scanAction === 'path' && scanState.phase === 'switching')
                  ? Loader
                  : FolderOpen
              "
              class="scan-icon"
            />
            {{
              scanAction === 'path' && scanState.phase === 'switching'
                ? busy
                : picking
                  ? '正在选择目录'
                  : library
                    ? '切换目录'
                    : '选择 LoRA 文件夹'
            }}
          </button>
          <button
            v-if="library"
            :disabled="picking || (!!busy && scanState.force)"
            @click="scan(true)"
          >
            <component
              :is="
                scanAction === 'force' || (!!busy && scanState.force)
                  ? Loader
                  : RefreshCw
              "
              class="scan-icon"
            />
            {{
              scanAction === 'force' || (!!busy && scanState.force)
                ? busy
                : '强制重扫'
            }}
          </button>
          <p v-if="busy && !scanState.force" class="muted" role="status">
            {{ busy }}
          </p>
        </section>
      </div>
      <Recipes v-else-if="page === '组合配方'" :key="library" />
      <Diagnostics
        v-else-if="page === '库体检'"
        ref="diagnostics"
        :key="library"
        @repair="
          (asset, repair) =>
            !scopeUncertain &&
            (selection = { asset, repair, initial: 0, origin: null })
        "
      />
      <Gallery
        v-if="library"
        v-show="
          !scopeUncertain && (page === '全部 LoRA' || page === '常用热度')
        "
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
        :anchor="selection.origin"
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
    <div
      class="notices"
      :inert="overlay"
      :key="scopeUncertain ? undefined : library"
      v-reflow="notices"
      role="status"
    >
      <TransitionGroup :css="false" @leave="dismiss">
        <div data-shift v-for="n in notices" :key="n.id" :data-kind="n.kind">
          <Toast @dismiss="notices = notices.filter((x) => x !== n)">
            {{ n.text }}
          </Toast>
        </div>
      </TransitionGroup>
    </div>
  </div>
</template>
