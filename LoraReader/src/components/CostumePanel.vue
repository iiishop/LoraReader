<script lang="ts">
import { inject, computed, ref, watch } from 'vue'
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
import { previewDrag } from '../composables/previewDrag'
import CostumeFan from './CostumeFan.vue'

import { Shirt, Check } from 'lucide-vue-next'
import { photo, type Picture, type Config } from '../api'
import { library } from '../stores/library'
import { mergePrompt, type Costume } from '../utils/costumes'
import Copy from './Copy.vue'
import '../styles/costumes.css'

const { active, down, canDrag } = inject(previewDrag)!
const props = defineProps<{
  rows: Costume[]
  pictures: Picture[]
  trigger: Config['activation_text']
  locked: boolean
  ready: boolean
  choice?: number
}>()
const emit = defineEmits<{
  manage: [index: number]
  open: [index: number, source: HTMLElement]
}>()
const manage = ref<HTMLButtonElement>()
defineExpose({
  get local() {
    return localIndex.value
  },
  setLocal(i: number) {
    localIndex.value = i
  },
  focusCard: (source: HTMLElement) => fan.value?.focusCard(source),
  focusManage: () => manage.value?.focus(),
})
const selected = defineModel<number>('selected', { required: true })
const row = computed(
  () => props.rows[props.choice ?? selected.value] ?? props.rows[0],
)
const single = computed(() => props.choice !== undefined)
const preview = defineModel<number>('preview', { required: true })
const localIndex = ref(0)
const index = computed({
  get: () => (single.value ? preview.value : localIndex.value),
  set: (i: number) => {
    if (single.value) preview.value = i
    else localIndex.value = i
  },
})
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
watch(
  () => props.rows[selected.value],
  (value) => (localIndex.value = value?.main_preview_index ?? 0),
  {
    immediate: true,
  },
)
const fan = ref<InstanceType<typeof CostumeFan>>()
</script>
<template>
  <CostumeFan
    ref="fan"
    v-if="ready && rows.length"
    v-show="!single || !!active"
    :inert="single && !active"
    :rows="rows"
    :pictures="pictures"
    :trigger="trigger"
    v-model:selected="selected"
    @open="(i, source) => emit('open', i, source)"
  />
  <button v-if="!ready" disabled>管理服装</button>
  <section v-else class="costumes" :class="{ single }" aria-label="服装">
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
      <div class="outfit" v-if="!single">
        <img
          v-if="current"
          :key="current.url"
          :src="photo(current.url, library)"
          alt="服装预览"
          draggable="false"
          :data-grab="canDrag ? '拖到服装封面' : undefined"
          @pointerdown="down($event, current, selected)"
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
          :data-preview-key="
            p
              ? JSON.stringify([choice ?? selected, p.filename, p.image_id])
              : undefined
          "
          :data-grab="canDrag && p ? p.filename + ' · 拖到服装封面' : undefined"
          @pointerdown="down($event, p, choice ?? selected)"
          :aria-pressed="index === i"
          :aria-label="'服装图 ' + (i + 1)"
          @click="index = i"
        >
          <img
            draggable="false"
            v-if="p"
            :src="photo(p.url, library)"
            alt=""
            loading="lazy"
          />
          <span v-else>缺图</span>
          <small v-if="i === row.main_preview_index">封面</small>
          <span
            v-if="index === i"
            class="thumbnail-ring"
            aria-hidden="true"
          /><Check v-if="index === i" aria-hidden="true" />
        </button>
      </div>
      <pre v-if="single">{{ row.prompt || '暂无服装词' }}</pre>
      <div
        v-if="mergePrompt([], row.prompt)"
        class="row wrap costume-actions"
        :key="choice ?? 'model'"
      >
        <Copy
          class="primary"
          :label="single ? '复制本体＋服装' : '复制完整词'"
          :value="mergePrompt(trigger, row.prompt)"
        />
        <Copy label="仅复制服装词" :value="row.prompt" />
      </div>
    </template>
  </section>
</template>
