<script setup lang="ts">
import {
  computed,
  nextTick,
  onBeforeUnmount,
  onMounted,
  ref,
  shallowRef,
  watch,
} from 'vue'
import { ChevronUp, ChevronDown } from 'lucide-vue-next'
import { photo, type Picture, type Config } from '../api'
import { library } from '../stores/library'
import { mergePrompt, type Costume } from '../utils/costumes'

import Copy from './Copy.vue'
import { motion, canAnimate } from '../composables/motion'

const props = defineProps<{
  rows: Costume[]
  pictures: Picture[]
  trigger: Config['activation_text']
}>()
const emit = defineEmits<{ open: [index: number, source: HTMLElement] }>()
const selected = defineModel<number>('selected', { required: true })
const center = computed(() => (props.rows[selected.value] ? selected.value : 0))
const entering = ref(canAnimate())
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
        i,
        d,
        src: src && !broken.value.has(src) ? src : undefined,
        style: {
          '--enter-x': -side.value * size.value * 0.65 + 'px',
          '--enter-y': -d * size.value * 0.6 + 'px',
          '--delay': depth * 36 + 'ms',
          translate: drag.value?.i === i ? dx.value + 'px' : '0px',
          transform: `translate(${-side.value * d * d * size.value * 0.09}px,${d * size.value * 0.82}px) rotate(${side.value * d * 10}deg) scale(${1 - depth * 0.14})`,
          opacity: depth > radius.value ? 0 : 1 - depth * 0.17,
          zIndex: 4 - depth,
        },
      }
    })
})

function layout() {
  cancel()
  const dialog = root.value!.closest('dialog')!
  const right = innerWidth - dialog.offsetLeft - dialog.offsetWidth
  side.value = right >= dialog.offsetLeft ? 1 : -1
  const room = Math.max(right, dialog.offsetLeft)
  radius.value = Math.min(props.rows.length - 1, innerHeight < 570 ? 1 : 2)
  const inline = innerWidth < 820 || innerHeight < 390
  size.value = inline
    ? 110
    : Math.floor(
        Math.min(
          184,
          (innerHeight - 112) / (radius.value * 1.64 + 1.38),
          room * 0.57,
        ),
      )
  left.value =
    side.value === 1
      ? innerWidth - right + size.value * 0.55
      : dialog.offsetLeft - size.value * 1.55
}
function move(i: number) {
  cancel()
  const focus = root.value?.querySelector('.fan-card:focus')
  selected.value = Math.min(props.rows.length - 1, Math.max(0, i))
  if (focus)
    nextTick(() =>
      root.value
        ?.querySelector<HTMLButtonElement>('[aria-current=true]')
        ?.focus({ preventScroll: true }),
    )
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
  const button = e.currentTarget as HTMLElement
  motion(button, {}, 0)
  entering.value = false
  pressed = e.pointerId
  button.setPointerCapture(e.pointerId)
  moved = false
  empty.value = false
  drag.value = { id: e.pointerId, i, x: e.clientX, y: e.clientY, button }
}
function track(e: PointerEvent) {
  const p = drag.value
  if (!p || p.id !== e.pointerId) return
  const x = e.clientX - p.x,
    y = e.clientY - p.y
  if (Math.hypot(x, y) > 6) moved = true
  if (moved && Math.abs(y) > Math.max(24, Math.abs(x))) return cancel()
  dx.value = x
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
onMounted(() => {
  layout()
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
  entering.value = false
})
onBeforeUnmount(() => {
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
    :class="{ entering }"
    @keydown="entering = false"
    aria-label="滚动挑选服装"
    :style="{ left: left + 'px', '--size': size + 'px', '--radius': radius }"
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
        aria-label="上一套"
        :disabled="center === 0"
        @click="move(center - 1)"
      >
        <ChevronUp />
      </button>
      <span>{{ center + 1 }} / {{ rows.length }}</span>
      <button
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
          <span v-else>暂无封面</span>
          <strong>{{ c.row.name || '未命名' }}</strong>
        </button>
      </div>
    </div>
    <div class="fan-hint" :class="{ visible: drag }">
      <span :class="{ armed: dx <= -threshold }"
        >← {{ dx <= -threshold ? '松开' : '左拖' }}复制本体＋服装</span
      >
      <span :class="{ armed: dx >= threshold }"
        >{{ dx >= threshold ? '松开' : '右拖' }}复制服装词 →</span
      >
    </div>
    <div class="fan-receipt" ref="receipt">
      <span v-if="empty" role="status">暂无服装词</span>
      <Copy v-else-if="payload" :value="payload" compact tabindex="-1" />
    </div>
  </section>
</template>
