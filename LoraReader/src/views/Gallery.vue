<script setup lang="ts">
import {
  ref,
  shallowRef,
  triggerRef,
  computed,
  reactive,
  watch,
  onMounted,
  onBeforeUnmount,
  nextTick,
} from 'vue'
import { ImagePlus, ChevronLeft, ChevronRight } from 'lucide-vue-next'
import {
  results,
  duplicate,
  library,
  revision,
  filters,
  query,
  reset,
  assets,
  scan,
  page,
  busy,
} from '../stores/library'
import { tag, empty } from '../stores/catalog'
import { photo, type Asset } from '../api'
import {
  layout,
  intersects,
  neighbor,
  windowTiles,
  densities,
  type Density,
  type Tile,
} from '../galleryLayout'
import Copy from '../components/Copy.vue'
import Badge from '../components/Badge.vue'
import Toolbar from '../components/Toolbar.vue'
const emit = defineEmits<{
  open: [a: Asset, index: number, source: HTMLImageElement | null]
}>()
const grid = ref<HTMLElement>(),
  scroller = ref<HTMLElement>(),
  current = ref(0)
const position = reactive(new Map<string, number>()),
  bad = reactive(new Set<string>())
const fullName = ref('')
function showName(e: FocusEvent, a: Asset) {
  const name = (e.currentTarget as HTMLElement).querySelector('strong')!
  fullName.value = name.scrollWidth > name.clientWidth ? a.rel_path : ''
}
function pic(a: Asset) {
  return Math.min(
    position.get(a.rel_path) || 0,
    Math.max(a.covers.length - 1, 0),
  )
}
function step(a: Asset, d: number) {
  position.set(a.rel_path, (pic(a) + a.covers.length + d) % a.covers.length)
}
function src(a: Asset) {
  return photo(a.covers[pic(a)], library.value, revision.value)
}
function open(a: Asset, i: number, e: Event) {
  current.value = i
  const img = (e.currentTarget as HTMLElement).querySelector('img')
  emit('open', a, pic(a), img)
}
const masonry = ref(false),
  density = ref<Density>('标准')
try {
  masonry.value = localStorage.getItem('gallery.mode') === 'masonry'
  const saved = localStorage.getItem('gallery.density')
  if (saved === '舒展' || saved === '紧凑') density.value = saved
} catch {
  /* Storage may be disabled in the host. */
}
watch([masonry, density], () => {
  try {
    localStorage.setItem('gallery.mode', masonry.value ? 'masonry' : 'grid')
    localStorage.setItem('gallery.density', density.value)
  } catch {
    /* Keep the session preference. */
  }
})

const width = ref(0),
  minimum = ref(188),
  gap = ref(16),
  caption = ref(68)
const top = ref(0),
  viewport = ref(0),
  inset = ref(0)
const ratios = shallowRef(new Map<string, number>())
const plan = computed(() => {
  const natural = masonry.value
  return layout(
    results.value.map((a) =>
      natural && a.covers.length ? (ratios.value.get(src(a)) ?? 1.25) : 1.25,
    ),
    width.value,
    minimum.value * densities[density.value],
    gap.value,
    caption.value,
  )
})
function visible(t: Tile) {
  return intersects(t, top.value, top.value + viewport.value)
}
const cards = computed(() =>
  width.value
    ? windowTiles(
        plan.value.items,
        top.value,
        top.value + viewport.value,
        viewport.value * 0.75,
      ).map((tile) => {
        const a = results.value[tile.i]
        return { tile, a, url: a.covers.length ? src(a) : '' }
      })
    : [],
)
const entry = computed(() => {
  const inView = cards.value.filter((c) => visible(c.tile))
  return (
    inView.find((c) => c.tile.i === current.value)?.tile.i ??
    inView[0]?.tile.i ??
    cards.value[0]?.tile.i
  )
})

// Admit six unfinished sources at once. Keep completed images only while
// mounted, so a fast scroll back also observes the concurrency budget.
const loaded = reactive(new Set<string>())
watch(cards, (list) => {
  const mounted = new Set(list.map((c) => c.url))
  for (const url of loaded) if (!mounted.has(url)) loaded.delete(url)
})
const admitted = computed(() => {
  const queue = cards.value.filter(
    (c) => c.url && !loaded.has(c.url) && !bad.has(c.url),
  )
  queue.sort((a, b) => Number(visible(b.tile)) - Number(visible(a.tile)))
  return new Set(queue.slice(0, 6).map((c) => c.url))
})
let frame = 0
function settled(e: Event, url: string) {
  const img = e.currentTarget as HTMLImageElement
  if (!grid.value?.contains(img) || img.getAttribute('src') !== url) return
  if (!img.naturalWidth || !img.naturalHeight) {
    bad.add(url)
    return
  }
  loaded.add(url)
  const ratio = img.naturalHeight / img.naturalWidth
  if (ratios.value.get(url) === ratio) return
  ratios.value.set(url, ratio)
  if (!frame)
    frame = requestAnimationFrame(() => {
      frame = 0
      triggerRef(ratios)
    })
}

let pinned: { i: number; offset: number; scroll: number } | undefined
function update() {
  const s = scroller.value
  if (!s) return
  if (s.scrollTop !== pinned?.scroll) pinned = undefined
  top.value = s.scrollTop - inset.value
}
function measure() {
  const el = grid.value,
    s = scroller.value
  if (!el || !s || !el.clientWidth) return
  const style = getComputedStyle(el)
  const rem = parseFloat(getComputedStyle(document.documentElement).fontSize)
  const header = s.querySelector('header')!
  const sticky =
    getComputedStyle(header).position === 'sticky' ? header.offsetHeight : 0
  width.value = el.clientWidth
  minimum.value = parseFloat(style.getPropertyValue('--minimum')) * rem
  gap.value = parseFloat(style.columnGap)
  caption.value = 3 * rem + 20
  viewport.value = s.clientHeight - sticky
  inset.value = el.offsetTop - sticky
  update()
}
const observer = new ResizeObserver(measure)
onMounted(() => {
  observer.observe(scroller.value!)
  observer.observe(scroller.value!.querySelector('header')!)
  observer.observe(grid.value!)
  measure()
})
onBeforeUnmount(() => {
  observer.disconnect()
  cancelAnimationFrame(frame)
})

// Preserve the leading visible card, or the active keyboard target, across
// repacking. Apply scroll after Vue has committed the new scroll extent.
watch(plan, (next, old) => {
  const s = scroller.value
  if (!s || !s.scrollTop || top.value < 0 || !old.size) return
  const active = old.items[current.value]
  const focused =
    active && grid.value?.contains(document.activeElement) && visible(active)
  // Keep the same anchor through successive image batches. A different
  // column may acquire an earlier visible index after each repack.
  const anchor = focused
    ? active
    : (pinned && old.items[pinned.i]) || old.items.find(visible)
  const target = anchor && next.items[anchor.i]
  if (!anchor || !target) return
  const original = pinned?.i === anchor.i ? pinned.offset : top.value - anchor.y
  const offset = Math.min(original, Math.max(0, target.bottom - target.y - 48))
  top.value = Math.max(0, target.y + offset)
  nextTick(() => {
    s.scrollTop = top.value + inset.value
    pinned = { i: anchor.i, offset: original, scroll: s.scrollTop }
    update()
  })
})
watch(revision, () => {
  position.clear()
  ratios.value.clear()
  loaded.clear()
  bad.clear()
  triggerRef(ratios)
})
watch(filters, () => {
  pinned = undefined
  current.value = 0
  scroller.value!.scrollTop = 0
  update()
})
async function focus(i: number, returning = false) {
  const s = scroller.value
  if (!s) return
  current.value = Math.max(0, Math.min(i, results.value.length - 1))
  if (!results.value.length) {
    s.querySelector<HTMLButtonElement>('.empty button')?.focus()
    return
  }
  await nextTick()
  const target = plan.value.items[current.value]
  if (!target || !s.isConnected) return
  if (
    !(returning && visible(target)) &&
    (target.y < top.value || target.bottom > top.value + viewport.value)
  ) {
    const y =
      target.y < top.value
        ? target.y
        : Math.min(target.y, target.bottom - viewport.value)
    s.scrollTop = inset.value + y
    update()
  }
  await nextTick()
  s.querySelector<HTMLButtonElement>(
    '[data-card="' + current.value + '"]',
  )?.focus({ preventScroll: true })
}
defineExpose({
  restore(a: Asset, index: number) {
    const i = results.value.findIndex((x) => x.rel_path === a.rel_path)
    if (i >= 0) position.set(a.rel_path, index)
    focus(i >= 0 ? i : current.value, true)
  },
})
function key(e: KeyboardEvent, i: number) {
  const target = neighbor(plan.value.items, i, e.key)
  if (target !== undefined) {
    e.preventDefault()
    focus(target)
  }
}
</script>
<template>
  <div class="scroll" ref="scroller" @scroll="update">
    <Toolbar v-model:masonry="masonry" v-model:density="density" />
    <div v-if="!results.length && !busy" class="empty">
      <template v-if="assets.length">
        <h2>没有匹配项</h2>
        <button @click="Object.assign(filters, empty())">清空筛选</button>
        <button @click="query = filters.q = ''">清除搜索</button>
        <button @click="reset">查看全部 LoRA</button>
      </template>
      <template v-else>
        <h2>目录中没有 LoRA</h2>
        <button @click="page = '设置'">换个目录</button>
        <button @click="scan(true)">重新扫描</button>
      </template>
    </div>
    <div
      ref="grid"
      class="grid"
      :class="{ masonry }"
      :style="{ height: plan.height + 'px' }"
    >
      <article
        v-for="{ a, tile, url } in cards"
        :style="{
          left: tile.x + 'px',
          top: tile.y + 'px',
          width: plan.size + 'px',
          '--cover-height': tile.cover + 'px',
        }"
        :key="a.rel_path"
        @keydown="key($event, tile.i)"
        @focusin="current = tile.i"
      >
        <button
          class="card"
          :data-card="tile.i"
          :tabindex="entry === tile.i ? 0 : -1"
          :title="a.rel_path"
          @click="open(a, tile.i, $event)"
          @focus="showName($event, a)"
          @blur="fullName = ''"
        >
          <span class="cover">
            <img
              v-if="loaded.has(url) || admitted.has(url)"
              :key="url"
              :src="url"
              alt=""
              :fetchpriority="visible(tile) ? 'high' : 'low'"
              decoding="async"
              @load="settled($event, url)"
              @error="settled($event, url)"
            />
            <span v-else-if="bad.has(url)" @click.stop="bad.delete(url)">
              预览无法读取 · 重试
            </span>
            <span v-else-if="url">加载中…</span>
            <template v-else>
              <ImagePlus />
              暂无预览
              <small>添加预览</small>
            </template>
          </span>
          <span
            v-if="fullName === a.rel_path"
            class="full-name"
            aria-hidden="true"
          >
            {{ a.rel_path }}
          </span>
          <strong class="cut">
            {{ a.base_name }}
            <small v-if="duplicate.has(a.name)">
              · {{ a.relative_path || '/' }}
            </small>
          </strong>
          <span class="row">
            <Badge :name="a.metadata.base_model" />
            <small
              v-if="
                a.config.error ||
                a.metadata.error ||
                a.config.preferred_weight === 0
              "
            >
              待核对
            </small>
            <small class="last">
              {{
                filters.sort === 'global_clicks'
                  ? a.global_clicks + ' 次 · '
                  : ''
              }}{{ a.covers.length ? pic(a) + 1 : 0 }} / {{ a.covers.length }}
            </small>
          </span>
        </button>
        <div class="quick" :class="{ short: tile.cover < 124 }">
          <Copy
            compact
            :value="tag(a)"
            :label="
              duplicate.has(a.name)
                ? '复制 · 标签不含目录，请核对目标文件'
                : '复制'
            "
            :tabindex="entry === tile.i ? 0 : -1"
          />
          <template v-if="a.covers.length > 1">
            <button
              :tabindex="entry === tile.i ? 0 : -1"
              title="上一张"
              @click="step(a, -1)"
            >
              <ChevronLeft />
            </button>
            <button
              :tabindex="entry === tile.i ? 0 : -1"
              title="下一张"
              @click="step(a, 1)"
            >
              <ChevronRight />
            </button>
          </template>
        </div>
      </article>
    </div>
  </div>
</template>
