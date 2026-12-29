<script setup lang="ts">
import {
  ref,
  shallowRef,
  shallowReactive,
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
  coverVersion,
  filters,
  query,
  reset,
  assets,
  scan,
  page,
  busy,
  problem,
  scanned,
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
import {
  cardOrigin,
  exitAt,
  motion,
  type CardOrigin,
  capture,
  flipVisible,
  inView,
  stopFlight,
} from '../composables/motion'
import Copy from '../components/Copy.vue'
import Badge from '../components/Badge.vue'
import Toolbar from '../components/Toolbar.vue'
const props = defineProps<{ covered: boolean }>()
const emit = defineEmits<{
  open: [a: Asset, index: number, source: CardOrigin]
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
function retry(event: Event, url: string) {
  const button = event.currentTarget as HTMLButtonElement
  button.parentElement
    ?.querySelector<HTMLElement>('.card')
    ?.focus({ preventScroll: true })
  bad.delete(url)
}
function needsReview(a: Asset) {
  return a.config.error || a.metadata.error || a.config.preferred_weight === 0
}
function pic(a: Asset) {
  return Math.min(
    position.get(a.rel_path) || 0,
    Math.max(a.covers.length - 1, 0),
  )
}
function step(a: Asset, d: number) {
  stopFlight()
  cancelFlip()
  position.set(a.rel_path, (pic(a) + a.covers.length + d) % a.covers.length)
}
function src(a: Asset) {
  return photo(a.covers[pic(a)], library.value, coverVersion(a.rel_path))
}
function open(a: Asset, i: number, e: Event) {
  current.value = i
  const s = scroller.value!
  pinned = {
    i,
    path: a.rel_path,
    offset: s.scrollTop - inset.value - plan.value.items[i].y,
    scroll: s.scrollTop,
  }
  const origin = cardOrigin(
    e.currentTarget as HTMLElement,
    a.covers.length && preview(a)?.url === src(a) ? src(a) : '',
  )
  cancelFlip()
  emit('open', a, pic(a), origin)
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
let epoch = 0
let flip: ReturnType<ReturnType<typeof flipVisible>>
function cancelFlip() {
  epoch++
  flip?.kill()
}
watch([masonry, density], ([mode], [oldMode]) => {
  const el = grid.value,
    s = scroller.value
  if (el && s) {
    stopFlight()
    const token = ++epoch
    // A mode round trip can retain a masonry anchor in the middle of a
    // grid row. A density change starts a new sequence at the visible edge.
    if (mode === oldMode) {
      const leading = [...el.querySelectorAll<HTMLElement>('.card')].find(
        (card) => inView(card, s),
      )
      const i = Number(leading?.dataset.card)
      const path = leading?.title
      pinned =
        leading && path
          ? {
              i,
              path,
              scroll: s.scrollTop,
              offset:
                s.getBoundingClientRect().top +
                s.clientHeight -
                viewport.value -
                leading.getBoundingClientRect().top,
            }
          : undefined
    }
    const play = flipVisible(el, s, mode === oldMode ? 0.18 : 0.24)
    // The plan watcher restores scroll on the first tick.
    nextTick(async () => {
      await nextTick()
      if (token === epoch) flip = play()
    })
  }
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
  rem = ref(16)
const top = ref(0),
  viewport = ref(0),
  inset = ref(0)
// Measure independently from placement. A preview change (even to a cached
// image) must not invalidate the layout underneath the current interaction.
const ratios = new Map<string, number>()
const slots = shallowRef<number[]>([])
const layoutInputs = computed(() => [
  library.value,
  density.value,
  width.value,
  rem.value,
])
// Keep the measured packing on a mode round trip. Covers that decoded
// while pinned must not move the leading column when masonry returns.
let masonrySlots: number[] | undefined
watch(
  [results, layoutInputs, revision, masonry],
  (
    [rows, inputs, version, mode],
    [previous, oldInputs, oldVersion, oldMode],
  ) => {
    if (rows !== previous || inputs !== oldInputs || version !== oldVersion)
      masonrySlots = undefined
    else if (oldMode && !mode) masonrySlots = slots.value
    else if (mode && masonrySlots) {
      slots.value = masonrySlots
      masonrySlots = undefined
      return
    }
    // A same-library scan or progressive batch can insert rows above the viewport
    // or refresh cover stamps. Carry measured slots by path so existing masonry
    // geometry never collapses.
    if (mode && oldMode && inputs === oldInputs && previous) {
      const heights = new Map(
        previous.map((a, i) => [a.rel_path, slots.value[i]]),
      )
      slots.value = rows.map((a) =>
        a.covers.length
          ? (heights.get(a.rel_path) ?? ratios.get(src(a)) ?? 1.25)
          : 1.25,
      )
      return
    }
    slots.value = rows.map((a) =>
      masonry.value && a.covers.length ? (ratios.get(src(a)) ?? 1.25) : 1.25,
    )
  },
  { immediate: true },
)
const plan = computed(() => {
  const extraLine =
    filters.sort === 'global_clicks' ||
    (density.value === '紧凑' && results.value.some(needsReview))
  return layout(
    slots.value,
    width.value,
    minimum.value * densities[density.value],
    gap.value,
    // Reserve a second metadata line for compact cards and heat counts.
    3 * rem.value + 24 + (extraLine ? 1.375 * rem.value + 2 : 0),
  )
})
function visible(t: Tile) {
  return intersects(t, top.value, top.value + viewport.value)
}
const ahead = ref(0)
let idle = 0
const cards = computed(() =>
  width.value
    ? windowTiles(
        plan.value.items,
        top.value + Math.min(0, ahead.value),
        top.value + viewport.value + Math.max(0, ahead.value),
        viewport.value * 0.75,
      ).map((tile) => {
        const a = results.value[tile.i]
        return { tile, a, url: a.covers.length ? src(a) : '' }
      })
    : [],
)
// Keep the path outside the focused card's controls, even at the
// bottom of the scrollport. Reposition after measured covers repack.
watch(
  [fullName, cards],
  () => {
    if (!fullName.value) return
    const card = grid.value?.querySelector<HTMLElement>('.card:focus-visible')
    const tip = card?.querySelector<HTMLElement>('.full-name')
    if (!card || !tip) return
    const r = card.getBoundingClientRect()
    tip.hidden =
      r.bottom <= innerHeight - viewport.value || r.top >= innerHeight
    if (tip.hidden) return
    const bounds = grid.value!.getBoundingClientRect()
    const bottom = innerHeight - 8
    tip.style.maxWidth = bounds.width + 'px'
    const { width, height } = tip.getBoundingClientRect()
    const above = r.top - height - 8
    const below = r.bottom + 8
    let x = Math.min(r.left, bounds.right - width)
    let y = below
    if (below + height > bottom) {
      if (above >= innerHeight - viewport.value) y = above
      else {
        // Tall covers can occupy the entire viewport. Use the wider side.
        const right = bounds.right - r.right > r.left - bounds.left
        x = right ? r.right + 8 : bounds.left
        const space = (right ? bounds.right : r.left - 8) - x
        if (space > 160) tip.style.maxWidth = space + 'px'
        else x = bounds.left
        y = bottom - tip.offsetHeight
      }
    }
    tip.style.left = x + 'px'
    tip.style.top = Math.max(8, y) + 'px'
  },
  { flush: 'post' },
)
const entry = computed(() => {
  const inView = cards.value.filter((c) => visible(c.tile))
  return (
    inView.find((c) => c.tile.i === current.value)?.tile.i ??
    inView[0]?.tile.i ??
    cards.value[0]?.tile.i
  )
})

// A mounted card can keep its decoded image while a rescan revalidates
// the same model and cover. Gallery instances are scoped to one library.
type Preview = { asset: Asset; url: string; cover: string; ratio: number }
const displayed = shallowReactive(new Map<string, Preview>())
function preview(a: Asset) {
  const old = displayed.get(a.rel_path)
  if (
    old &&
    old.asset.mtime_ns === a.mtime_ns &&
    old.asset.file_size === a.file_size &&
    old.cover === a.covers[pic(a)]
  )
    return old
}
// Prune after the anchor watcher has moved the virtual window.
watch(
  cards,
  (list) => {
    const mounted = new Set(
      list.filter((c) => preview(c.a)).map((c) => c.a.rel_path),
    )
    for (const path of displayed.keys())
      if (!mounted.has(path)) displayed.delete(path)
  },
  { flush: 'post' },
)

// Admit at most six unfinished images, including during revalidation.
const admitted = computed<Set<string>>((previous) => {
  const queue = cards.value.filter(
    (c) => c.url && preview(c.a)?.url !== c.url && !bad.has(c.url),
  )
  // During a fling, target the entering rows and finish requests still
  // headed into view. At rest visible cards always come first.
  function priority({ tile, url }: (typeof queue)[number]) {
    if (!ahead.value) return Number(visible(tile))
    const edge = top.value + ahead.value
    if (
      previous?.has(url) &&
      (ahead.value > 0
        ? tile.bottom > top.value
        : tile.y < top.value + viewport.value)
    )
      return 3
    return intersects(tile, edge, edge + viewport.value)
      ? 2
      : Number(visible(tile))
  }
  queue.sort((a, b) => priority(b) - priority(a))
  return new Set(queue.slice(0, 6).map((c) => c.url))
})
let frame = 0
// Shortest-column packing is prefix-stable. Only the unexposed suffix
// can adopt measured heights without changing any visible target.
function packAhead() {
  frame = 0
  const s = scroller.value
  if (!s || !masonry.value || props.covered || pinned) return
  const focused = grid.value?.contains(document.activeElement)
    ? plan.value.items[current.value]?.bottom
    : 0
  const edge = Math.max(
    s.scrollTop - inset.value + viewport.value,
    focused ?? 0,
  )
  let changed = false
  for (const { tile, url } of cards.value) {
    const ratio = ratios.get(url)
    if (tile.y < edge || !ratio || ratio === slots.value[tile.i]) continue
    slots.value[tile.i] = ratio
    changed = true
  }
  if (changed) triggerRef(slots)
}
function sources(a: Asset, url: string) {
  const old = preview(a)?.url
  const urls = old ? [old] : []
  if (url !== old && admitted.value.has(url)) urls.push(url)
  return urls
}
function settled(e: Event, a: Asset, url: string) {
  const img = e.currentTarget as HTMLImageElement
  if (
    src(a) !== url ||
    !grid.value?.contains(img) ||
    img.getAttribute('src') !== url
  )
    return
  if (!img.naturalWidth || !img.naturalHeight) {
    displayed.delete(a.rel_path)
    bad.add(url)
    return
  }
  const ratio = img.naturalHeight / img.naturalWidth
  displayed.set(a.rel_path, {
    asset: a,
    url,
    cover: a.covers[pic(a)],
    ratio,
  })
  ratios.set(url, ratio)
  if (masonry.value && !frame) frame = requestAnimationFrame(packAhead)
}

let pinned:
  { path: string; i: number; offset: number; scroll: number } | undefined
function update() {
  const s = scroller.value
  if (!s) return
  if (s.scrollTop !== pinned?.scroll) pinned = undefined
  top.value = s.scrollTop - inset.value
}
function scroll() {
  const previous = top.value
  update()
  const delta = top.value - previous
  clearTimeout(idle)
  // Lead by roughly three scroll events, bounded for scrollbar jumps.
  const limit = viewport.value * 1.5
  ahead.value =
    Math.abs(delta) > 80 && Math.abs(delta) < viewport.value
      ? Math.min(limit, Math.max(-limit, delta * 3))
      : 0
  if (ahead.value) idle = window.setTimeout(() => (ahead.value = 0), 60)
}
function measure() {
  const el = grid.value,
    s = scroller.value
  if (!el || !s || !el.clientWidth) return
  const style = getComputedStyle(el)
  rem.value = parseFloat(getComputedStyle(document.documentElement).fontSize)
  const header = s.querySelector('header')!
  // Leave room for at least the card caption and a usable image target.
  header.classList.toggle(
    'scroll-away',
    s.clientHeight - header.offsetHeight < 6 * rem.value,
  )
  const sticky =
    getComputedStyle(header).position === 'sticky' ? header.offsetHeight : 0
  s.style.setProperty('--sticky-height', sticky + 'px')
  width.value = el.clientWidth
  minimum.value = parseFloat(style.getPropertyValue('--minimum')) * rem.value
  gap.value = parseFloat(style.columnGap)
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
  cancelFlip()
  clearTimeout(idle)
  observer.disconnect()
  cancelAnimationFrame(frame)
})

// Preserve the leading visible card, or the active keyboard target, across
// repacking. Apply scroll after Vue has committed the new scroll extent.
watch(
  [plan, viewport, inset, results],
  ([next, , , rows], [old, oldHeight, oldInset, previous]) => {
    const s = scroller.value
    if (!s || !old.size) return
    if (pinned && previous[pinned.i]?.rel_path !== pinned.path)
      pinned = undefined
    // Settings hides the gallery during a forced scan. Hidden elements report zero.
    const oldTop = s.clientHeight ? s.scrollTop - oldInset : top.value
    const active = old.items[current.value]
    const focused =
      active &&
      grid.value?.contains(document.activeElement) &&
      intersects(active, oldTop, oldTop + oldHeight)
    if (!focused && (oldTop + oldInset <= 0 || oldTop < 0)) return
    const action =
      focused &&
      grid.value?.querySelector<HTMLElement>('.quick button:focus-visible')
    // Keep the same anchor through successive image batches. A different
    // column may acquire an earlier visible index after each repack.
    const anchor = focused
      ? active
      : (pinned && old.items[pinned.i]) ||
        old.items.find((t) => intersects(t, oldTop, oldTop + oldHeight))
    if (!anchor) return
    const path = previous[anchor.i]?.rel_path
    const index =
      rows[anchor.i]?.rel_path === path
        ? anchor.i
        : rows.findIndex((a) => a.rel_path === path)
    const target = next.items[index]
    if (!target) return
    if (current.value === anchor.i) current.value = index
    if (pinned?.path === path) pinned.i = index
    // Packing the buffer must not scroll a partially visible focused card.
    if (
      oldHeight === viewport.value &&
      oldInset === inset.value &&
      old.size === next.size &&
      anchor.y === target.y &&
      anchor.bottom === target.bottom
    )
      return
    const original = pinned?.path === path ? pinned.offset : oldTop - anchor.y
    // Insertions can move a barely visible row. Keep its exact offset
    // unless the card shrank and would disappear behind the toolbar.
    const offset =
      target.cover >= anchor.cover && old.size === next.size
        ? original
        : Math.min(original, Math.max(0, target.bottom - target.y - 48))
    // Clamp the focused tile before the virtual window can unmount it.
    const y = target.y + offset
    top.value = focused
      ? Math.max(
          0,
          Math.min(target.y, Math.max(y, target.bottom - viewport.value)),
        )
      : Math.max(0, y)
    nextTick(() => {
      s.scrollTop = top.value + inset.value
      // A layout change moves the button without firing focusin.
      // Recheck ownership after Vue has placed it and restored the card.
      if (action && action === document.activeElement) revealQuickAction(action)
      pinned = {
        path,
        i: index,
        offset: original,
        scroll: s.scrollTop,
      }
      update()
    })
  },
)
watch([width, viewport, inset], cancelFlip)
watch(revision, () => {
  stopFlight()
  cancelFlip()
  position.clear()
  ratios.clear()
  bad.clear()
})
watch(filters, () => {
  stopFlight()
  cancelFlip()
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
  // Native focus can scroll synchronously before its scroll event fires.
  update()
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
  async restore(a: Asset, index: number, shot?: ReturnType<typeof capture>) {
    pinned = undefined
    const sameAsset = (x: Asset) =>
      x.rel_path === a.rel_path &&
      x.file_size === a.file_size &&
      x.mtime_ns === a.mtime_ns
    const i = results.value.findIndex(sameAsset)
    if (i >= 0) {
      position.set(a.rel_path, index)
      if (
        shot?.image.naturalWidth &&
        results.value[i].covers[index] &&
        shot.key === src(results.value[i])
      ) {
        const url = src(results.value[i])
        const ratio = shot.image.naturalHeight / shot.image.naturalWidth
        ratios.set(url, ratio)
      }
    }
    await focus(i >= 0 ? i : (entry.value ?? 0), true)
    const item = results.value[i],
      s = scroller.value
    if (!s || !item || !sameAsset(item)) return
    const card = s.querySelector<HTMLElement>('[data-card="' + i + '"]')
    if (
      !card ||
      card.closest('article')?.dataset.path !== a.rel_path ||
      !inView(card, s)
    )
      return
    if (pic(item) !== index || !item.covers[index]) return { card }
    const image = card.querySelector('img')
    const url = src(item)
    if (
      !image ||
      image.getAttribute('src') !== url ||
      !image.complete ||
      !image.naturalWidth ||
      image.currentSrc !== image.src ||
      bad.has(url) ||
      !inView(image, s)
    )
      return { card }
    return {
      card,
      image,
      url,
      fit: masonry.value ? ('contain' as const) : ('cover' as const),
    }
  },
})
function revealQuickAction(button: EventTarget | null) {
  if (button instanceof HTMLElement && button.matches(':focus-visible'))
    button.scrollIntoView({ block: 'nearest', inline: 'nearest' })
}
function key(e: KeyboardEvent, i: number) {
  const target = neighbor(plan.value.items, i, e.key)
  if (target !== undefined) {
    e.preventDefault()
    focus(target)
  }
}
const leaveEmpty = exitAt(4, 0.12)
function enterEmpty(el: Element) {
  motion(el, { opacity: 0, y: 4 }, 0.12)
}
</script>
<template>
  <div class="scroll" ref="scroller" @scroll="scroll">
    <Toolbar v-model:masonry="masonry" v-model:density="density" />
    <div v-if="busy && !scanned && !assets.length" class="scan-progress">
      <strong>{{ busy }}</strong>
      <span class="muted"
        >首批模型就绪后将自动显示，扫描期间可先切换页面、调整筛选或更换目录</span
      >
    </div>
    <div
      v-if="busy && !scanned && !assets.length"
      class="scan-grid"
      aria-hidden="true"
      :style="{
        gridTemplateColumns: 'repeat(' + plan.columns + ', 1fr)',
        gap: gap + 'px',
      }"
    >
      <div v-for="i in plan.columns * 3" :key="i" />
    </div>
    <Transition :css="false" @enter="enterEmpty" @leave="leaveEmpty"
      ><div
        v-if="!results.length && !busy && scanned && !problem"
        class="empty"
      >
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
      </div></Transition
    >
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
        :key="JSON.stringify([library, a.rel_path])"
        :data-path="a.rel_path"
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
          <span
            class="cover"
            :aria-busy="!!url && preview(a)?.url !== url && !bad.has(url)"
          >
            <img
              v-for="source in sources(a, url)"
              :key="source"
              :class="{
                retained: source !== url,
                tall: (preview(a)?.ratio ?? 0) * plan.size > tile.cover,
              }"
              :src="source"
              alt=""
              :fetchpriority="visible(tile) ? 'high' : 'low'"
              decoding="async"
              @load="settled($event, a, source)"
              @error="settled($event, a, source)"
            />
            <span v-if="bad.has(url)">预览无法读取</span>
            <template v-else-if="!url">
              暂无预览
              <small><ImagePlus /> 添加预览</small>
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
            <Badge plain :name="a.metadata.base_model" />
            <small v-if="needsReview(a)">待核对</small>
            <small
              class="last"
              v-if="filters.sort === 'global_clicks' || a.covers.length > 1"
            >
              <template v-if="filters.sort === 'global_clicks'"
                >{{ a.global_clicks }} 次{{
                  a.covers.length > 1 ? ' · ' : ''
                }}</template
              >
              <template v-if="a.covers.length > 1"
                >{{ pic(a) + 1 }} / {{ a.covers.length }}</template
              >
            </small>
          </span>
        </button>
        <button
          v-if="bad.has(url)"
          class="retry-cover"
          :tabindex="entry === tile.i ? 0 : -1"
          @click="retry($event, url)"
        >
          重试
        </button>
        <div
          class="quick"
          :class="{ short: tile.cover < 124 }"
          @focusin="revealQuickAction($event.target)"
        >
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

<style scoped>
.cover[aria-busy='true'] img.retained {
  visibility: visible;
}
.cover[aria-busy='true'] img:not(.retained) {
  position: absolute;
}
</style>
