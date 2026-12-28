<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount } from 'vue'
import { motion } from '../composables/motion'
import Layer from '../components/Layer.vue'
import { preview } from '../stores/recipe'
import { library } from '../stores/library'
defineProps<{ pictures: string[]; version: string }>()
const emit = defineEmits<{ close: [] }>()
const selected = defineModel<string[]>({ required: true })
const failed = ref([false, false])
const attempts = ref([0, 0])
function retry(i: number) {
  attempts.value[i]++
  failed.value[i] = false
}
const linked = ref(true)
const initial = () => ({ scale: 1, x: 0, y: 0 })
const views = ref([initial(), initial()])
const tools = ref<HTMLElement>()
onMounted(() => motion(tools.value!, { y: -4, opacity: 0 }, 0.16))
const grid = ref<HTMLElement>()
const frames = ref([
  { width: 0, height: 0, ratio: 1 },
  { width: 0, height: 0, ratio: 1 },
])
const observer = new ResizeObserver((entries) => {
  for (const { target, contentRect } of entries) {
    const frame = frames.value[Number((target as HTMLElement).dataset.index)]
    frame.width = contentRect.width
    frame.height = contentRect.height
  }
})
onMounted(() =>
  grid.value?.querySelectorAll('.pair').forEach((el) => observer.observe(el)),
)
onBeforeUnmount(() => observer.disconnect())
function loaded(i: number, e: Event) {
  const img = e.target as HTMLImageElement
  frames.value[i].ratio = img.naturalWidth / img.naturalHeight
}
function sync(i: number) {
  if (linked.value) views.value[1 - i] = { ...views.value[i] }
}
function reset(i: number) {
  failed.value[i] = false
  attempts.value[i] = 0
  views.value[i] = initial()
  sync(i)
}
// The element fills its frame, but only the contained bitmap can be panned.
// Keep a normalized center for the pair and clamp each rendered image separately.
function bounds(i: number) {
  const { width, height, ratio } = frames.value[i]
  const { scale } = views.value[i]
  const w = Math.min(width, height * ratio) * scale
  const h = Math.min(height, width / ratio) * scale
  return {
    w,
    h,
    x: Math.max(0, (w - width) / 2),
    y: Math.max(0, (h - height) / 2),
  }
}
function clamp(n: number, max: number) {
  return Math.min(max, Math.max(-max, n))
}
function transform(i: number) {
  const b = bounds(i),
    v = views.value[i]
  return `translate(${clamp(v.x * b.w, b.x)}px,${clamp(v.y * b.h, b.y)}px) scale(${v.scale})`
}
function zoom(i: number, delta: number) {
  const v = views.value[i]
  v.scale = Math.min(12, Math.max(1, v.scale * delta))
  const b = bounds(i)
  v.x = b.w ? clamp(v.x, b.x / b.w) : 0
  v.y = b.h ? clamp(v.y, b.y / b.h) : 0
  sync(i)
}
function pan(i: number, e: PointerEvent) {
  const el = e.currentTarget as HTMLElement
  if (!el.hasPointerCapture(e.pointerId)) return
  const v = views.value[i],
    b = bounds(i)
  if (!b.w || !b.h || v.scale === 1) return
  v.x = clamp(clamp(v.x * b.w, b.x) + e.movementX, b.x) / b.w
  v.y = clamp(clamp(v.y * b.h, b.y) + e.movementY, b.y) / b.h
  sync(i)
}
function wheel(i: number, e: WheelEvent) {
  if (e.ctrlKey || e.metaKey || (views.value[i].scale === 1 && e.deltaY > 0))
    return
  e.preventDefault()
  zoom(i, Math.exp(-e.deltaY * 0.0015))
}
</script>
<template>
  <Layer kind="viewer" label="效果图对比" @close="emit('close')">
    <div ref="tools" class="line compare-tools">
      <button @click="emit('close')">返回配方</button>
      <label>
        <input type="checkbox" v-model="linked" @change="sync(0)" />
        联动缩放
      </label>
      <button @click="views = [initial(), initial()]">复位</button>
    </div>
    <div class="compare" ref="grid">
      <section v-for="(v, i) in views" :key="i">
        <div class="line">
          <label>
            更换 {{ i ? 'B' : 'A' }}
            <select v-model="selected[i]" @change="reset(i)">
              <option
                v-for="p in pictures"
                :key="p"
                :value="p"
                :disabled="p === selected[1 - i]"
              >
                {{ decodeURIComponent(p.split('/').at(-1)!) }}
              </option>
            </select>
          </label>
          <button @click="zoom(i, 0.8)">−</button>
          {{ Math.round(v.scale * 100) }}%
          <button @click="zoom(i, 1.25)">+</button>
        </div>
        <div
          class="pair"
          :data-index="i"
          :class="{ zoomed: v.scale > 1 }"
          @pointerdown="
            ($event.currentTarget as HTMLElement).setPointerCapture(
              $event.pointerId,
            )
          "
          @pointermove="pan(i, $event)"
          @wheel="wheel(i, $event)"
        >
          <button v-if="failed[i]" @pointerdown.stop @click="retry(i)">
            {{ i ? 'B' : 'A' }} 加载失败 · 重试
          </button>
          <img
            v-else
            :key="selected[i]"
            @error="failed[i] = true"
            @load="loaded(i, $event)"
            :src="
              preview(selected[i], library, version) +
              (attempts[i] ? '&retry=' + attempts[i] : '')
            "
            :alt="i ? 'B' : 'A'"
            draggable="false"
            :style="{ transform: transform(i) }"
          />
        </div>
      </section>
    </div>
  </Layer>
</template>
