<script lang="ts">
import { computed, ref, watch } from 'vue'
import { motion, canAnimate, usePlate, inView } from '../composables/motion'

// Both strips move only the ring. Never interpolate a change of collection.
export function useThumbnailRing(
  collection: () => unknown,
  index: () => number,
) {
  const strip = ref<HTMLElement>()
  let last = -Infinity
  watch(
    [collection, index],
    ([group, to], [previous, from], cleanup) => {
      const now = performance.now()
      const rapid = now - last < 100
      last = group === previous ? now : -Infinity
      const root = strip.value
      if (!root || group !== previous || rapid || !canAnimate()) return
      const buttons = root.querySelectorAll('button')
      const ring = buttons[to]?.querySelector('.thumbnail-ring')
      const dialog = root.closest('dialog')
      if (!buttons[from] || !ring || !dialog || !inView(root, dialog)) return
      const a = buttons[from].getBoundingClientRect()
      const b = buttons[to].getBoundingClientRect()
      const bounds = root.getBoundingClientRect()
      if (
        Math.abs(a.top - b.top) > 1 ||
        Math.min(a.left, b.left) < bounds.left ||
        Math.max(a.right, b.right) > bounds.right
      )
        return
      const tween = motion(ring, { x: a.left - b.left }, 0.1)
      cleanup(() => tween?.kill())
    },
    { flush: 'post' },
  )
  return strip
}
</script>
<script setup lang="ts">
import { nextTick, shallowRef } from 'vue'
import CostumeFan from './CostumeFan.vue'
import Layer from './Layer.vue'
import { Shirt, Check } from 'lucide-vue-next'
import { photo, type Picture, type Config } from '../api'
import { library } from '../stores/library'
import { mergePrompt, type Costume } from '../utils/costumes'
import Copy from './Copy.vue'
import '../styles/costumes.css'

const props = defineProps<{
  rows: Costume[]
  pictures: Picture[]
  trigger: Config['activation_text']
  locked: boolean
  ready: boolean
  single?: boolean
}>()
const emit = defineEmits<{ manage: [index: number] }>()
const manage = ref<HTMLButtonElement>()
defineExpose({ focusManage: () => manage.value?.focus() })
const selected = defineModel<number>('selected', { required: true })
const row = computed(() => props.rows[selected.value] ?? props.rows[0])
const index = ref(0)
const strip = useThumbnailRing(
  () => row.value,
  () => index.value,
)
const tabs = ref<HTMLElement>()
const plate = ref<HTMLElement>()
function align(target: HTMLElement, tab: HTMLElement) {
  // Cancel any in-flight horizontal slide before snapping to a new row.
  motion(target, {}, 0)
  Object.assign(target.style, {
    left: tab.offsetLeft + 'px',
    top: tab.offsetTop + 'px',
    width: tab.offsetWidth + 'px',
    height: tab.offsetHeight + 'px',
  })
}
const place = usePlate()
watch(
  [selected, tabs],
  ([current], [previous], cleanup) => {
    const button = tabs.value?.querySelector<HTMLElement>('[aria-pressed=true]')
    const el = plate.value
    if (!el || !button) return
    if (
      current !== previous &&
      el.offsetHeight &&
      el.offsetTop === button.offsetTop
    )
      place(el, button)
    else align(el, button)
    const observer = new ResizeObserver(() => {
      if (
        el.offsetLeft !== button.offsetLeft ||
        el.offsetTop !== button.offsetTop ||
        el.offsetWidth !== button.offsetWidth ||
        el.offsetHeight !== button.offsetHeight
      )
        align(el, button)
    })
    observer.observe(tabs.value!)
    observer.observe(button)
    cleanup(() => observer.disconnect())
  },
  { flush: 'post', immediate: true },
)
const images = computed(() =>
  row.value?.previews.map((name) =>
    props.pictures.find((p) => p.filename === name),
  ),
)
const failed = ref<string>()
const current = computed(() => {
  const image = images.value?.[index.value]
  return image?.url === failed.value ? undefined : image
})
watch(row, (value) => (index.value = value?.main_preview_index ?? 0), {
  immediate: true,
})
const source = shallowRef<HTMLElement>()
const sheet = ref<HTMLElement>()
const choice = ref(0)
const singleIndex = ref(0)
let zoom: ReturnType<typeof motion>
async function open(i: number, button: HTMLElement) {
  const a = button.getBoundingClientRect()
  source.value = button
  choice.value = i
  await nextTick()
  const el = sheet.value
  if (!el) return
  el.style.setProperty('--anchor', a.left + a.width / 2 + 'px')
  const b = el.getBoundingClientRect()
  zoom = motion(
    el,
    {
      x: a.left + a.width / 2 - b.left - b.width / 2,
      y: a.top + a.height / 2 - b.top - b.height / 2,
      scale: Math.min(1, a.width / b.width),
      opacity: 0.35,
    },
    0.24,
  )
}
function dismiss() {
  const button = source.value
  if (!button) return
  const a = sheet.value?.getBoundingClientRect()
  zoom?.kill()
  source.value = undefined
  nextTick(() => {
    if (!button.isConnected || source.value) return
    if (button.closest('[inert]')) {
      // A shorter window can turn the source into a non-interactive buffer.
      button
        .closest('.costume-fan')
        ?.querySelector<HTMLElement>('.fan-card[aria-current=true]')
        ?.focus()
      return
    }
    button.focus({ preventScroll: true })
    if (!a) return
    const b = button.getBoundingClientRect()
    if (!b.width) return
    zoom = motion(
      button,
      {
        x: a.left + a.width / 2 - b.left - b.width / 2,
        y: a.top + a.height / 2 - b.top - b.height / 2,
        scale: Math.min(2, a.width / b.width),
        opacity: 0.5,
      },
      0.18,
    )
  })
}
function manageChoice() {
  selected.value = choice.value
  dismiss()
  emit('manage', choice.value)
}
watch(
  () => props.rows,
  () => {
    zoom?.kill()
    source.value = undefined
  },
)
watch(source, (_, __, cleanup) => {
  const resize = () => zoom?.kill()
  window.addEventListener('resize', resize)
  cleanup(() => {
    window.removeEventListener('resize', resize)
    resize()
  })
})
</script>
<template>
  <CostumeFan
    v-if="ready && rows.length && !single"
    :rows="rows"
    :pictures="pictures"
    :trigger="trigger"
    v-model:selected="selected"
    @open="open"
  />
  <Layer
    v-if="source && rows[choice]"
    kind="viewer"
    class="costume-layer"
    label="服装详情"
    @close="dismiss"
    @keydown.stop
  >
    <div class="fan-shade" @click.self="dismiss">
      <div ref="sheet" class="fan-sheet">
        <button autofocus class="close-detail" @click="dismiss">返回</button>
        <h2>{{ rows[choice].name || '未命名' }}</h2>
        <CostumePanel
          single
          :rows="[rows[choice]]"
          :pictures="pictures"
          :trigger="trigger"
          :locked="locked"
          :ready="ready"
          v-model:selected="singleIndex"
          @manage="manageChoice"
        />
      </div>
    </div>
  </Layer>
  <button v-if="!ready" disabled>管理服装</button>
  <section v-else class="costumes" aria-label="服装">
    <div class="row wrap">
      <Shirt /><strong v-if="!single">服装 · {{ rows.length }}</strong>
      <button
        class="manage"
        ref="manage"
        :disabled="locked"
        @click="$emit('manage', rows.indexOf(row))"
      >
        {{ row ? '管理服装' : '添加服装' }}
      </button>
    </div>
    <template v-if="row">
      <div v-if="!single" ref="tabs" class="row wrap outfit-tabs">
        <span aria-hidden="true" ref="plate" class="outfit-plate" />
        <button
          v-for="(item, i) in rows"
          :key="i"
          :aria-pressed="item === row"
          @click="selected = i"
        >
          {{ i + 1 }} · {{ item.name || '未命名' }}
        </button>
      </div>
      <div class="outfit">
        <img
          v-if="current"
          :key="current.url"
          :src="photo(current.url, library)"
          alt="服装预览"
          @error="failed = current?.url"
        />
        <small v-else>{{
          images.length ? '预览缺失 · 请在管理服装中解绑' : '未绑定预览'
        }}</small>
        <pre>{{ row.prompt || '暂无服装词' }}</pre>
      </div>
      <div
        v-if="images.length"
        :key="selected"
        class="strip thumbnails"
        ref="strip"
      >
        <button
          v-for="(p, i) in images"
          :key="i"
          :class="{ missing: !p }"
          :aria-pressed="index === i"
          :aria-label="'服装图 ' + (i + 1)"
          @click="index = i"
        >
          <img v-if="p" :src="photo(p.url, library)" alt="" loading="lazy" />
          <span v-else>缺图</span>
          <small v-if="i === row.main_preview_index">封面</small>
          <span
            v-if="index === i"
            class="thumbnail-ring"
            aria-hidden="true"
          /><Check v-if="index === i" aria-hidden="true" />
        </button>
      </div>
      <div v-if="row.prompt.trim()" class="row wrap">
        <Copy label="复制服装词" :value="row.prompt" />
        <Copy label="复制完整词" :value="mergePrompt(trigger, row.prompt)" />
      </div>
    </template>
  </section>
</template>
