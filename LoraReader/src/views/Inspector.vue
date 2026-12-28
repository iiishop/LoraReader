<script setup lang="ts">
import { ref, watch, computed, onMounted, nextTick } from 'vue'
import {
  ArrowLeft,
  Minus,
  Plus,
  ChevronLeft,
  ChevronRight,
  Scan,
} from 'lucide-vue-next'
import Layer from '../components/Layer.vue'
import UsedLoras from '../components/UsedLoras.vue'
import Copy from '../components/Copy.vue'
import { useLatest } from '../composables/latest'
import { useFlight, motion, capture, leave } from '../composables/motion'
import { request, photo, type Asset, type Picture, type Info } from '../api'
import { library } from '../stores/library'
const props = defineProps<{
  picture: Picture
  index: number
  total: number
  flightKey: string
  origin: HTMLImageElement | null
}>()
const emit = defineEmits<{
  lookup: [target: Asset | string]
  step: [delta: number]
  close: [image?: HTMLImageElement]
}>()
const panel = ref(false),
  canvas = ref<HTMLElement>(),
  image = ref<HTMLImageElement>(),
  scale = ref(1),
  x = ref(0),
  y = ref(0),
  broken = ref(false)
const { load, data, loading, error, clear } = useLatest<Info>()
const flight = useFlight()
const fields = {
  positive: 'Prompt',
  negative: 'Negative',
  seed: 'Seed',
  steps: 'Steps',
  sampler: 'Sampler',
  cfg: 'CFG',
  model: 'Model',
} as const
const values = computed(() =>
  Object.entries(fields).map(([key, label]) => ({
    label,
    text: String(data.value?.[key as keyof typeof fields] ?? ''),
  })),
)
const all = computed(() =>
  values.value
    .filter((v) => v.text)
    .map((v) => v.label + ': ' + v.text)
    .join('\n'),
)
function read() {
  load(() =>
    request<Info>(
      props.picture.url.slice(1).replace('preview?', 'png-info?'),
      library.value,
    ),
  )
}
watch(
  [panel, () => props.picture],
  () => {
    clear()
    if (panel.value) read()
  },
  { flush: 'sync' },
)
function imageError() {
  flight.stop()
  broken.value = true
}
function reset() {
  flight.stop()
  scale.value = 1
  x.value = y.value = 0
}
watch(
  () => props.picture,
  () => {
    reset()
    broken.value = false
  },
  { flush: 'sync' },
)
onMounted(() => {
  if (canvas.value)
    flight.fly(capture(props.origin, props.flightKey), canvas.value, 0.26)
})
function zoom(n: number, px = 0, py = 0) {
  flight.stop()
  const next = Math.max(0.05, Math.min(n, 32))
  x.value = px - ((px - x.value) * next) / scale.value
  y.value = py - ((py - y.value) * next) / scale.value
  scale.value = next
}
function wheel(e: WheelEvent) {
  if (e.ctrlKey || e.metaKey) return
  e.preventDefault()
  const r = canvas.value!.getBoundingClientRect()
  zoom(
    scale.value * Math.exp(-e.deltaY * 0.0015),
    e.clientX - r.x - r.width / 2,
    e.clientY - r.y - r.height / 2,
  )
}
function original() {
  const el = image.value
  if (!el?.naturalWidth) return
  zoom(Math.max(el.naturalWidth / el.width, el.naturalHeight / el.height))
}
let dx = 0,
  dy = 0
function down(e: PointerEvent) {
  if ((e.target as Element).closest('button')) return
  flight.stop()
  canvas.value?.setPointerCapture(e.pointerId)
  dx = e.clientX - x.value
  dy = e.clientY - y.value
}
function drag(e: PointerEvent) {
  if (canvas.value?.hasPointerCapture(e.pointerId)) {
    x.value = e.clientX - dx
    y.value = e.clientY - dy
  }
}
function close() {
  if (panel.value && innerWidth < 960) panel.value = false
  else emit('close', image.value)
}
function key(e: KeyboardEvent) {
  if (e.isComposing || (e.target as Element).closest('input,textarea,select'))
    return
  if (e.key === 'ArrowLeft' || e.key === 'ArrowRight') {
    e.preventDefault()
    const d = e.key === 'ArrowLeft' ? -1 : 1
    if (e.shiftKey) x.value += d * 32
    else emit('step', d)
  }
  if (e.key === 'ArrowUp' || e.key === 'ArrowDown') {
    e.preventDefault()
    y.value += e.key === 'ArrowUp' ? -32 : 32
  }
}
const button = ref<HTMLButtonElement>()
const info = ref<HTMLElement>()
const expanded = ref(new Set<string>())
function toggle(label: string) {
  if (!expanded.value.delete(label)) expanded.value.add(label)
}
watch(
  () => props.picture,
  () => {
    expanded.value.clear()
    if (info.value?.contains(document.activeElement))
      nextTick(() => info.value?.focus())
    if (info.value) info.value.scrollTop = 0
  },
)
watch(panel, () => {
  flight.stop()
  if (!panel.value) {
    button.value?.focus()
    return
  }
  nextTick(() => {
    if (info.value) {
      info.value.focus()
      motion(info.value, { x: 12, opacity: 0 }, 0.2)
    }
  })
})
</script>
<template>
  <Layer kind="viewer" label="大图检查器" @close="close" @keydown.stop="key">
    <div class="row wrap tools">
      <div class="row wrap" role="group" aria-label="返回与图序">
        <button autofocus @click="close">
          <ArrowLeft />
          返回
        </button>
        <button title="上一张" @click="emit('step', -1)">
          <ChevronLeft />
        </button>
        {{ index + 1 }} / {{ total }}
        <button title="下一张" @click="emit('step', 1)">
          <ChevronRight />
        </button>
      </div>
      <div class="row wrap" role="group" aria-label="缩放">
        <button @click="reset">
          <Scan />
          适合窗口
        </button>
        <button @click="original">100%</button>
        <button title="缩小" @click="zoom(scale / 1.25)"><Minus /></button>
        <button title="放大" @click="zoom(scale * 1.25)"><Plus /></button>
      </div>
      <button
        :aria-expanded="panel"
        ref="button"
        class="last"
        :class="{ on: panel }"
        @click="panel = !panel"
      >
        {{ panel ? '收起参数' : '生成参数' }}
      </button>
    </div>
    <div class="stage" :class="{ split: panel }">
      <div
        ref="canvas"
        class="canvas"
        @wheel="wheel"
        @pointerdown="down"
        @pointermove="drag"
      >
        <img
          v-if="!broken"
          :key="picture.url"
          ref="image"
          :alt="picture.filename"
          :src="photo(picture.url, library)"
          :style="{
            transform:
              'translate(' + x + 'px,' + y + 'px) scale(' + scale + ')',
          }"
          draggable="false"
          @error="imageError"
        />
        <button v-else @click="broken = false">预览无法读取 · 重试</button>
      </div>
      <Transition :css="false" @leave="leave">
        <section
          v-if="panel"
          class="info"
          ref="info"
          tabindex="-1"
          aria-label="生成参数"
        >
          <h2>{{ picture.filename }}</h2>
          <p v-if="loading">正在读取参数</p>
          <p v-else-if="error" class="danger">
            {{ error }}
            <button @click="read">重试</button>
          </p>
          <template v-else-if="data" :key="picture.url">
            <p v-if="!data.raw && !all && !data.loras?.length">
              这张图没有生成参数
            </p>
            <template v-else>
              <p class="muted">
                {{
                  data.blocks.prompt || data.blocks.workflow
                    ? 'ComfyUI'
                    : 'A1111'
                }}
                <span v-if="values.some((v) => !v.text)"
                  >· 仅识别到部分参数</span
                >
              </p>
              <UsedLoras
                v-if="data.loras?.length"
                :items="data.loras"
                @lookup="emit('lookup', $event)"
              />
              <div v-for="v in values" :key="v.label" class="field">
                <div class="row">
                  <strong>{{ v.label }}</strong>
                  <Copy
                    v-if="v.text"
                    :value="v.text"
                    :label="'复制 ' + v.label"
                    :compact="v.label !== 'Prompt'"
                  />
                </div>
                <pre :class="{ expanded: expanded.has(v.label) }">{{
                  v.text || '未提供'
                }}</pre>
                <button
                  v-if="v.text.length > 180 || v.text.split('\n').length > 6"
                  @click="toggle(v.label)"
                >
                  {{ expanded.has(v.label) ? '收起' : '展开全文' }}
                </button>
              </div>
              <Copy v-if="all" :value="all" label="复制全部参数" />
              <details v-if="data.raw">
                <summary>原始文本</summary>
                <Copy :value="data.raw" label="复制原文" />
                <pre>{{ data.raw }}</pre>
              </details>
            </template>
          </template>
        </section>
      </Transition>
    </div>
  </Layer>
</template>
