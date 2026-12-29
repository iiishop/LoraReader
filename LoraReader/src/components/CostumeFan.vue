<script setup lang="ts">
import {
  inject,
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  shallowRef,
  watch,
} from 'vue'
import { ChevronUp, ChevronDown, ImageOff } from 'lucide-vue-next'
import { photo, type Picture, type Config } from '../api'
import { library } from '../stores/library'
import { mergePrompt, type Costume } from '../utils/costumes'

import Copy from './Copy.vue'
import { settleFan, spreadFan } from '../composables/motion'

import { previewDrag } from '../composables/previewDrag'
const { active, position, hit, badge } = inject(previewDrag)!
const props = defineProps<{
  rows: Costume[]
  pictures: Picture[]
  trigger: Config['activation_text']
}>()
const emit = defineEmits<{ open: [index: number, source: HTMLElement] }>()
const selected = defineModel<number>('selected', { required: true })
const center = computed(() =>
  active.value
    ? position.value
    : props.rows[selected.value]
      ? selected.value
      : 0,
)

const root = ref<HTMLElement>()
const side = ref(1)
const left = ref(0)
const size = ref(150)
const radius = ref(2)
const broken = ref(new Set<string>())
const covers = computed(
  () =>
    new Map(
      props.pictures.map((p) => [p.filename, photo(p.url, library.value)]),
    ),
)
const cards = computed(() => {
  const start = Math.max(0, center.value - radius.value - 1)
  return props.rows
    .slice(start, center.value + radius.value + 2)
    .map((row, j) => {
      const i = start + j,
        d = i - center.value,
        depth = Math.abs(d)
      const src = covers.value.get(row.previews[row.main_preview_index])
      return {
        row,
        count: row.previews.filter(Boolean).length,
        i,
        d,
        src: src && !broken.value.has(src) ? src : undefined,
        style: {
          '--gap': d > 0 ? 'var(--reserved,0px)' : '0px',
          translate:
            drag.value?.i === i ? dx.value + 'px var(--gap)' : '0px var(--gap)',
          transform: `translate(${-side.value * d * d * size.value * 0.09}px,${d * size.value * 0.82}px) rotate(${side.value * d * 10}deg) scale(${1 - depth * 0.14})`,
          opacity: depth > radius.value ? 0 : 1,
          zIndex: 4 - depth,
        },
      }
    })
})

const inline = ref(false)
const feedback = ref<HTMLElement>()
const direction = ref(0)
const pulledBack = ref(false)
const missing = computed(
  () => drag.value && !mergePrompt([], props.rows[drag.value.i]?.prompt ?? ''),
)

// The fan's translate establishes a containing block. Measure obstacles in
// viewport coordinates, converting only the final position to local pixels.
function placeFeedback(x: number, y: number, card: HTMLElement) {
  const fan = root.value,
    box = feedback.value
  if (!fan || !box || !drag.value) return
  const dialog = fan.closest('dialog')!
  const area = inline.value
    ? dialog.getBoundingClientRect()
    : new DOMRect(0, 0, innerWidth, innerHeight)
  const base = fan.getBoundingClientRect()
  const w = box.offsetWidth,
    h = box.offsetHeight
  const avoid = [
    fan.querySelector('.fan-nav'),
    dialog.querySelector('.close-detail'),
    card.querySelector('strong'),
    fan.querySelector('[aria-current=true] strong'),
  ].flatMap((el) => (el ? [el.getBoundingClientRect()] : []))
  const left = Math.max(area.left + 6, Math.min(x - w / 2, area.right - w - 6))
  const top = Math.max(area.top + 6, Math.min(y - h / 2, area.bottom - h - 6))
  const candidates = [
    [left, y - h - 16],
    [left, y + 16],
    [x - w - 16, top],
    [x + 16, top],
    [left, area.bottom - h - 8],
    [area.left + 8, area.top + 8],
  ]
  const row = fan.querySelector('.fan-space')!.getBoundingClientRect()
  if (row.height)
    candidates.unshift([
      base.left + (base.width - w) / 2,
      row.top + (row.height - h) / 2,
    ])
  // A card may be at either edge after keyboard navigation or manual scroll.
  for (const obstacle of avoid) {
    candidates.push([left, obstacle.top - h - 4], [left, obstacle.bottom + 4])
  }
  const safe = candidates.find(
    ([l, t]) =>
      l >= area.left &&
      l + w <= area.right &&
      t >= area.top &&
      t + h <= area.bottom &&
      (x < l || x > l + w || y < t || y > t + h) &&
      avoid.every(
        (r) =>
          l + w <= r.left || l >= r.right || t + h <= r.top || t >= r.bottom,
      ),
  )
  const nav = avoid[0]
  const [l, t] = safe ?? [
    left,
    nav && nav.bottom + h < area.bottom ? nav.bottom + 1 : area.top + 4,
  ]
  box.style.left = l - base.left + 'px'
  box.style.top = t - base.top + 'px'
}

// Fixed cards sit outside the scrollport. Only inline cards need revealing,
// and only the model dialog may scroll (never its gallery or the document).
function revealInDialog(target: HTMLElement) {
  if (!inline.value) return
  const dialog = target.closest('dialog')
  if (!dialog) return
  const view = dialog.getBoundingClientRect()
  const box = target.getBoundingClientRect()
  const padding = Math.max(12, view.height * 0.15)
  const nav = root.value?.querySelector('.fan-nav')?.getBoundingClientRect()
  // Prefer the card's usual position, but keep the whole navigation row
  // above it when both fit. In short windows the focus ring takes priority.
  const edge = 12
  const fits = nav && box.bottom - nav.top + 2 * edge <= view.height
  const top = fits ? nav.top - edge : Infinity
  const centered = box.top + box.height / 2 - (view.top + view.height / 2)
  const visible =
    box.top >= view.top + Math.min(68, padding) &&
    box.bottom <= view.bottom - Math.min(64, padding)
  const offset = Math.min(visible ? 0 : centered, top - view.top)
  if (!offset) return

  dialog.scrollTop = Math.max(
    0,
    Math.min(
      dialog.scrollHeight - dialog.clientHeight,
      dialog.scrollTop + offset,
    ),
  )
}

function focusCard(preferred?: HTMLElement | null) {
  const fan = root.value
  if (!fan?.isConnected) return
  const card =
    preferred?.isConnected &&
    fan.contains(preferred) &&
    !preferred.closest('[inert]')
      ? preferred
      : fan.querySelector<HTMLElement>('.fan-card[aria-current=true]')
  if (!card) return
  revealInDialog(card)
  card.focus({ preventScroll: true })
  if (document.activeElement !== card) return
  return card
}
defineExpose({ focusCard })

let restoring = false
function layout() {
  cancel()
  if (root.value) settleFan(root.value)
  const active = root.value?.querySelector<HTMLElement>('.fan-card:focus')
  const dialog = root.value!.closest('dialog')!
  const right = innerWidth - dialog.offsetLeft - dialog.offsetWidth
  side.value = right >= dialog.offsetLeft ? 1 : -1
  const room = Math.max(right, dialog.offsetLeft)
  radius.value = Math.min(props.rows.length - 1, innerHeight < 570 ? 1 : 2)
  inline.value = innerWidth < 820 || innerHeight < 390
  size.value = inline.value
    ? 110
    : Math.floor(
        Math.min(
          184,
          (innerHeight - 112) / (radius.value * 1.64 + 1.38),
          (room - 40) / 1.5,
        ),
      )
  // The outer card extends 0.87 widths toward the panel at 20 degrees.
  // Reserve enough space for that edge, the nav and the tilted backplate.
  const inset = Math.max(size.value * 0.9, 86) + 20
  const edge = side.value === 1 ? innerWidth - right : dialog.offsetLeft
  left.value = edge + side.value * inset - size.value / 2
  if (active && !restoring) {
    restoring = true
    nextTick(() => {
      restoring = false
      if (
        !root.value ||
        (document.activeElement !== active &&
          document.activeElement !== document.body)
      )
        return
      if (!active.isConnected || active.closest('[inert]')) focusCard()
      else if (inline.value) {
        revealInDialog(active)
      }
    })
  }
}
function move(i: number) {
  cancel()
  const focus = root.value?.querySelector('.fan-card:focus')
  selected.value = Math.min(props.rows.length - 1, Math.max(0, i))
  if (focus) nextTick(() => focusCard())
}
let delta = 0,
  last = 0
function wheel(e: WheelEvent) {
  if (e.ctrlKey) return
  e.preventDefault()
  cancel()
  const dy = e.deltaY * (e.deltaMode ? 40 : 1)
  if (e.timeStamp - last > 160 || dy * delta < 0) delta = 0
  last = e.timeStamp
  delta += dy
  if (Math.abs(delta) >= 32) {
    move(center.value + Math.sign(delta))
    delta = 0
  }
}

const threshold = 52
const drag = shallowRef<{
  id: number
  i: number
  x: number
  y: number
  button: HTMLElement
}>()
const dx = ref(0)
// Capture may be lost over the backdrop. The browser then synthesizes
// a click on the common ancestor (the model dialog) after pointerup.
let pressed: number | undefined
function resetPress() {
  pressed = undefined
}
function swallowClick(e: MouseEvent) {
  if (
    pressed !== undefined &&
    e.detail &&
    (e as PointerEvent).pointerId === pressed
  ) {
    e.stopPropagation()
    resetPress()
  }
}
let moved = false
const receipt = ref<HTMLElement>()
const payload = ref('')
const empty = ref(false)
let timer: number
function cancel() {
  // A previous success must not reappear when this gesture rolls back.
  if (drag.value) payload.value = ''
  release()
}
function release() {
  const p = drag.value
  drag.value = undefined
  dx.value = 0
  if (p?.button.hasPointerCapture(p.id)) p.button.releasePointerCapture(p.id)
}
function down(e: PointerEvent, i: number) {
  if (!e.isPrimary || e.button !== 0 || drag.value) return
  direction.value = 0
  pulledBack.value = false
  payload.value = ''
  const button = e.currentTarget as HTMLElement
  if (root.value) settleFan(root.value)
  pressed = e.pointerId
  button.setPointerCapture(e.pointerId)
  moved = false
  empty.value = false
  drag.value = { id: e.pointerId, i, x: e.clientX, y: e.clientY, button }
  nextTick(() => placeFeedback(e.clientX, e.clientY, button))
}
function track(e: PointerEvent) {
  const p = drag.value
  if (!p || p.id !== e.pointerId) return
  const x = e.clientX - p.x,
    y = e.clientY - p.y
  if (Math.hypot(x, y) > 6) moved = true
  if (moved && Math.abs(y) > Math.max(24, Math.abs(x))) return cancel()
  if (Math.abs(x) >= threshold) pulledBack.value = true
  if (Math.abs(x) > 6) direction.value = Math.sign(x)
  dx.value = x
  nextTick(() => placeFeedback(e.clientX, e.clientY, p.button))
}
async function finish(e: PointerEvent) {
  track(e)
  const p = drag.value
  if (!p || p.id !== e.pointerId) return
  const x = dx.value
  if (!moved) {
    cancel()
    return emit('open', p.i, p.button)
  }
  if (Math.abs(x) < threshold) return cancel()
  release()
  const prompt = props.rows[p.i].prompt
  if (!prompt.trim() || !mergePrompt([], prompt)) {
    empty.value = true
    clearTimeout(timer)
    timer = window.setTimeout(() => (empty.value = false), 1500)
    return
  }
  // Delegate pending, deduplication, fallback and success to the same Copy control.
  payload.value = x < 0 ? mergePrompt(props.trigger, prompt) : prompt
  await nextTick()
  receipt.value?.querySelector('button')?.click()
}
function escape(e: KeyboardEvent) {
  if (!drag.value) return
  if (e.key === 'Escape') {
    e.preventDefault()
    e.stopPropagation()
  }
  cancel()
}
let positionObserver: MutationObserver
onMounted(() => {
  layout()
  nextTick(() => {
    if (root.value) spreadFan(root.value)
  })
  // mountDetail reanchors twice on resize, including the next frame after
  // gallery reflow. Follow both writes without measuring GSAP transforms.
  const dialog = root.value!.closest('dialog')!
  let { left, top } = dialog.style
  positionObserver = new MutationObserver(() => {
    if (left === dialog.style.left && top === dialog.style.top) return
    left = dialog.style.left
    top = dialog.style.top
    layout()
  })
  positionObserver.observe(dialog, {
    attributes: true,
    attributeFilter: ['style'],
  })
  window.addEventListener('pointerdown', resetPress, true)
  window.addEventListener('click', swallowClick, true)
  window.addEventListener('resize', layout)
  window.addEventListener('blur', cancel)
  window.addEventListener('keydown', escape, true)
})
watch(
  () => props.rows,
  () => {
    layout()
    payload.value = ''
    broken.value.clear()
  },
)
watch(center, () => {
  cancel()
  payload.value = ''
  empty.value = false
  if (root.value) settleFan(root.value)
})
onBeforeUnmount(() => {
  positionObserver.disconnect()
  cancel()
  clearTimeout(timer)
  window.removeEventListener('pointerdown', resetPress, true)
  window.removeEventListener('click', swallowClick, true)
  window.removeEventListener('resize', layout)
  window.removeEventListener('blur', cancel)
  window.removeEventListener('keydown', escape, true)
})
</script>
<template>
  <section
    ref="root"
    class="costume-fan"
    :class="{ inline, sorting: active }"
    aria-label="滚动挑选服装"
    :style="{
      left: left + 'px',
      '--size': size + 'px',
      '--radius': radius,
    }"
    @wheel="wheel"
    @keydown.up.prevent="move(center - 1)"
    @keydown.down.prevent="move(center + 1)"
    @keydown.home.prevent="move(0)"
    @keydown.end.prevent="move(rows.length - 1)"
  >
    <div
      v-if="rows.length > 1"
      class="fan-nav"
      :style="{
        transform:
          'translateY(' +
          (radius - Math.min(radius, center)) * size * 0.82 +
          'px)',
      }"
    >
      <button
        data-step="-1"
        aria-label="上一套"
        :disabled="center === 0"
        @click="move(center - 1)"
      >
        <ChevronUp />
      </button>
      <span>{{ center + 1 }} / {{ rows.length }}</span>
      <button
        data-step="1"
        aria-label="下一套"
        :disabled="center === rows.length - 1"
        @click="move(center + 1)"
      >
        <ChevronDown />
      </button>
    </div>
    <div
      v-for="c in cards"
      :key="c.i"
      class="fan-slot"
      :style="c.style"
      :inert="Math.abs(c.d) > radius"
      :class="{ held: drag?.i === c.i }"
    >
      <div class="fan-face">
        <button
          class="fan-card"
          :data-index="c.i"
          :aria-description="c.count + ' 张可用预览'"
          :class="{
            above: c.d < 0,
            hit: hit === c.i,
            included: badge(c.i) === '已包含',
          }"
          :aria-label="'查看服装 ' + (c.i + 1) + ' ' + c.row.name"
          :aria-current="c.d === 0"
          :tabindex="c.d === 0 ? 0 : -1"
          @pointerdown="down($event, c.i)"
          @pointermove="track"
          @pointerup="finish"
          @lostpointercapture="cancel"
          @pointercancel="cancel"
          @click.stop="
            !$event.detail &&
            !drag &&
            emit('open', c.i, $event.currentTarget as HTMLElement)
          "
        >
          <img
            v-if="c.src"
            :key="c.src"
            :src="c.src"
            draggable="false"
            alt=""
            @error="broken.add(c.src)"
          />
          <ImageOff
            v-else
            class="missing-cover"
            aria-label="暂无封面"
            role="img"
          />
          <strong
            :data-number="!active ? c.i + 1 : undefined"
            :data-count="!active ? c.count : undefined"
            ><template v-if="active">{{ c.i + 1 }} · </template
            >{{ c.row.name || '未命名'
            }}<template v-if="active">
              · {{ c.count }} {{ badge(c.i) }}</template
            ></strong
          >
        </button>
      </div>
    </div>
    <div class="fan-space" aria-hidden="true" />
    <div ref="feedback" class="fan-feedback">
      <div v-if="drag" class="fan-hint visible">
        <span v-if="missing">暂无服装词</span>
        <span v-else-if="pulledBack && Math.abs(dx) < threshold">松开取消</span>
        <template v-else>
          <span v-if="direction <= 0" :class="{ armed: dx <= -threshold }"
            >← {{ dx <= -threshold ? '松开' : '左拖' }}复制本体＋服装</span
          >
          <span v-if="direction >= 0" :class="{ armed: dx >= threshold }"
            >{{ dx >= threshold ? '松开' : '右拖' }}仅复制服装词 →</span
          >
        </template>
      </div>
      <div class="fan-receipt" ref="receipt">
        <span v-if="empty" role="status">暂无服装词</span>
        <Copy v-else-if="payload" :value="payload" compact tabindex="-1" />
      </div>
    </div>
  </section>
</template>
