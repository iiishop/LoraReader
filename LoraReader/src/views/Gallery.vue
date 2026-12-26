<script setup lang="ts">
import {
  ref,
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
import Copy from '../components/Copy.vue'
import Badge from '../components/Badge.vue'
import Toolbar from '../components/Toolbar.vue'
const emit = defineEmits<{
  open: [a: Asset, index: number, source: HTMLImageElement | null]
}>()
const grid = ref<HTMLElement>(),
  scroller = ref<HTMLElement>(),
  current = ref(0),
  columns = ref(1),
  row = ref(330),
  start = ref(0),
  end = ref(20)
const position = reactive(new Map<string, number>()),
  bad = reactive(new Set<string>())
const entry = computed(() =>
  current.value >= start.value && current.value < end.value
    ? current.value
    : start.value,
)
const cards = computed(() => results.value.slice(start.value, end.value))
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
function update() {
  const el = scroller.value
  if (!el) return
  const offset = Math.max(0, el.scrollTop - (grid.value?.offsetTop || 0))
  start.value = Math.max(0, Math.floor(offset / row.value) - 2) * columns.value
  end.value =
    (Math.ceil((offset + el.clientHeight) / row.value) + 2) * columns.value
}
function measure() {
  const el = grid.value,
    s = scroller.value
  if (!el || !s || !el.clientWidth) return
  const style = getComputedStyle(el),
    gap = parseFloat(style.columnGap),
    rem = parseFloat(getComputedStyle(document.documentElement).fontSize)
  // Row height follows the 4:5 frame and two caption lines. Preserve the
  // first visible asset across changes to the available width or font size.
  const cols = Math.max(
    1,
    Math.floor(
      (el.clientWidth + gap) /
        (parseFloat(style.getPropertyValue('--minimum')) * rem + gap),
    ),
  )
  const offset = Math.max(0, s.scrollTop - el.offsetTop),
    index = Math.floor(offset / row.value) * columns.value,
    delta = offset % row.value
  columns.value = cols
  row.value = ((el.clientWidth + gap) / cols) * 1.25 - gap * 1.25 + 3 * rem + 36
  nextTick(() => {
    if (offset)
      s.scrollTop = el.offsetTop + Math.floor(index / cols) * row.value + delta
    update()
  })
}
const observer = new ResizeObserver(measure)
onMounted(() => {
  observer.observe(scroller.value!)
  observer.observe(scroller.value!.querySelector('header')!)
  measure()
})
onBeforeUnmount(() => observer.disconnect())
watch(revision, () => {
  position.clear()
  bad.clear()
  nextTick(measure)
})
watch(filters, () => {
  current.value = 0
  scroller.value!.scrollTop = 0
  update()
  nextTick(measure)
})
watch(
  () => results.value.length,
  () => nextTick(measure),
)
async function focus(i: number) {
  const s = scroller.value
  if (!s) return
  current.value = Math.max(0, Math.min(i, results.value.length - 1))
  if (!results.value.length) {
    s.querySelector<HTMLButtonElement>('.empty button')?.focus()
    return
  }
  if (current.value < start.value || current.value >= end.value) {
    s.scrollTop =
      (grid.value?.offsetTop || 0) +
      Math.floor(current.value / columns.value) * row.value
    update()
  }
  await nextTick()
  s.querySelector<HTMLButtonElement>(
    '[data-card="' + current.value + '"]',
  )?.focus()
}
defineExpose({
  restore(a: Asset, index: number) {
    const i = results.value.findIndex((x) => x.rel_path === a.rel_path)
    if (i >= 0) position.set(a.rel_path, index)
    focus(i >= 0 ? i : current.value)
  },
})
function key(e: KeyboardEvent, i: number) {
  const d = (
    {
      ArrowRight: 1,
      ArrowLeft: -1,
      ArrowDown: columns.value,
      ArrowUp: -columns.value,
    } as Record<string, number>
  )[e.key]
  if (d) {
    e.preventDefault()
    focus(i + d)
  }
}
</script>
<template>
  <div class="scroll" ref="scroller" @scroll="update">
    <Toolbar />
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
      :style="{
        gridTemplateColumns: 'repeat(' + columns + ',minmax(0,1fr))',
        gridAutoRows: row + 'px',
        height: Math.ceil(results.length / columns) * row + 'px',
        paddingTop: Math.floor(start / columns) * row + 'px',
      }"
    >
      <article
        v-for="(a, j) in cards"
        :key="a.rel_path"
        @keydown="key($event, start + j)"
        @focusin="current = start + j"
      >
        <button
          class="card"
          :data-card="start + j"
          :tabindex="entry === start + j ? 0 : -1"
          :title="a.rel_path"
          @click="open(a, start + j, $event)"
          @focus="showName($event, a)"
          @blur="fullName = ''"
        >
          <span class="cover">
            <img
              v-if="a.covers.length && !bad.has(src(a))"
              :src="src(a)"
              alt=""
              loading="lazy"
              decoding="async"
              @error="bad.add(src(a))"
            />
            <span v-else-if="a.covers.length" @click.stop="bad.delete(src(a))">
              预览无法读取 · 重试
            </span>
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
        <div class="quick">
          <Copy
            compact
            :value="tag(a)"
            :label="
              duplicate.has(a.name)
                ? '复制 · 标签不含目录，请核对目标文件'
                : '复制'
            "
            :tabindex="entry === start + j ? 0 : -1"
          />
          <template v-if="a.covers.length > 1">
            <button
              :tabindex="entry === start + j ? 0 : -1"
              title="上一张"
              @click="step(a, -1)"
            >
              <ChevronLeft />
            </button>
            <button
              :tabindex="entry === start + j ? 0 : -1"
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
