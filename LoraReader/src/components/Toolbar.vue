<script setup lang="ts">
import { computed, ref, watch, onMounted, onBeforeUnmount, nextTick } from 'vue'
import {
  LayoutGrid,
  Columns3,
  Search,
  ChevronDown,
  ArrowUp,
  X,
  SlidersHorizontal,
} from 'lucide-vue-next'
import {
  busy,
  scanned,
  scanState,
  assets,
  filters as f,
  query,
  page,
  results,
} from '../stores/library'
import {
  facets,
  facet,
  supportsIllustrious,
  empty,
  type Facet,
} from '../stores/catalog'
import Badge from './Badge.vue'
import {
  motion,
  usePlate,
  useSelection,
  rollDigits,
  exitAt,
} from '../composables/motion'
import { densities, type Density } from '../galleryLayout'
const masonry = defineModel<boolean>('masonry', { required: true })
const density = defineModel<Density>('density', { required: true })
const vLayout = useSelection('[aria-pressed=true]')
const hideMenu = exitAt(0, 0.15, 0.97)
const plate = ref<HTMLElement>(),
  move = usePlate()
const popup = ref<Facet | '全部' | ''>(''),
  box = ref<HTMLElement>(),
  digits = ref<HTMLElement>(),
  trigger = ref<HTMLButtonElement>()
const options = computed(() =>
  facets.map((k) => {
    const values = new Set(assets.value.map((a) => facet(a, k)))
    if (k === '基模型' && assets.value.some(supportsIllustrious))
      values.add('Illustrious')
    return [...values].sort((a, b) =>
      a.localeCompare(b, 'zh', { numeric: true }),
    )
  }),
)
const count = computed(() =>
  facets.reduce((sum, k) => sum + f[k].length, +f.missing),
)
let timer: number
const composing = ref(false)
function submit() {
  clearTimeout(timer)
  if (!composing.value) f.q = query.value
}
watch(query, () => {
  clearTimeout(timer)
  timer = window.setTimeout(submit, 120)
})
function finish() {
  close()
  trigger.value?.focus()
}
function close() {
  popup.value = ''
}
let scrollport: HTMLElement | null
function anchorMenu() {
  if (!popup.value || !scrollport || !trigger.value) return
  const bounds = scrollport.getBoundingClientRect()
  const r = trigger.value.getBoundingClientRect()
  if (
    r.bottom <= bounds.top ||
    r.top >= bounds.bottom ||
    r.right <= bounds.left ||
    r.left >= bounds.right
  )
    return close()
  const el = box.value?.querySelector<HTMLElement>('.menu:not([inert])')
  if (el) position(el)
}
onMounted(() => {
  scrollport = box.value!.closest('.scroll')
  scrollport?.addEventListener('scroll', anchorMenu)
})
window.addEventListener('resize', close)
function outside(e: Event) {
  if (
    !(e.target as Element).closest('.menu,[aria-expanded]') ||
    !box.value?.contains(e.target as Node)
  )
    close()
}
document.addEventListener('pointerdown', outside)
onBeforeUnmount(() => {
  scrollport?.removeEventListener('scroll', anchorMenu)
  window.removeEventListener('resize', close)
  clearTimeout(timer)
  document.removeEventListener('pointerdown', outside)
})
async function show(e: Event, key: typeof popup.value) {
  const current = e.currentTarget as HTMLButtonElement
  trigger.value = current
  popup.value = popup.value === key ? '' : key
  await nextTick()
  if (!popup.value || trigger.value !== current) return
  const el = box.value?.querySelector<HTMLElement>('.menu:not([inert])')
  if (!el) return
  if (plate.value) move(plate.value, trigger.value)
  position(el)
  motion(el, { scale: 0.97, opacity: 0 }, 0.18)
  el.focus({ preventScroll: true })
}
function position(el: HTMLElement) {
  const r = trigger.value!.getBoundingClientRect()
  const below = innerHeight - r.bottom - 14,
    above = r.top - 14
  const flip = below < el.scrollHeight && above > below
  const left = Math.max(8, Math.min(r.left, innerWidth - el.offsetWidth - 12))
  el.style.left = left + 'px'
  el.style.maxHeight = Math.max(0, flip ? above : below) + 'px'
  el.style.top = (flip ? r.top - 4 - el.offsetHeight : r.bottom + 4) + 'px'
  el.style.transformOrigin =
    Math.min(el.offsetWidth, Math.max(0, r.left + r.width / 2 - left)) +
    'px ' +
    (flip ? 'bottom' : 'top')
}
watch(
  count,
  () => {
    const el = box.value?.querySelector<HTMLElement>('.menu:not([inert])')
    if (el && plate.value && trigger.value) {
      move(plate.value, trigger.value)
      position(el)
    }
  },
  { flush: 'post' },
)
let lastChange = -Infinity
let previousQuery = f.q
const numbers = computed(() =>
  String(results.value.length).padStart(
    String(assets.value.length).length,
    ' ',
  ),
)
watch(
  numbers,
  (n, old) => {
    const now = performance.now()
    const direct =
      now - lastChange < 140 ||
      f.q !== previousQuery ||
      query.value !== f.q ||
      document.activeElement?.matches('input[type=search]') ||
      !box.value?.contains(document.activeElement)
    previousQuery = f.q
    lastChange = now
    rollDigits(digits.value?.querySelectorAll('i') ?? [], old, n, !!direct)
  },
  { flush: 'post' },
)
const heading = computed(
  () => f.folder || (!f.recursive ? '根目录' : page.value),
)
const statusText = computed(() => {
  if (!busy.value) return ''
  if (scanState.partial && assets.value.length) {
    return (
      '已就绪 ' +
      assets.value.length +
      (scanState.total ? ' / ' + scanState.total : '') +
      ' · 后台扫描中'
    )
  }
  if (scanned.value || assets.value.length) {
    return scanState.total > 0
      ? '正在更新 ' + scanState.processed + ' / ' + scanState.total
      : '正在更新'
  }
  return busy.value
})
</script>
<template>
  <header @keydown.esc="popup && !$event.isComposing && finish()">
    <div class="row title">
      <div class="title-main">
        <h1 class="cut" :title="heading">{{ heading }}</h1>
        <select aria-label="目录范围" v-model="f.recursive">
          <option :value="true">包含子目录</option>
          <option :value="false">仅当前目录</option>
        </select>
        <span v-if="scanned || assets.length" class="muted title-count">
          匹配
          <b ref="digits">
            <i v-for="(d, i) in numbers" :key="i">{{ d }}</i>
          </b>
          / {{ scanState.partial ? '已载入' : '全库' }} {{ assets.length }}
        </span>
        <span
          class="muted title-status"
          :class="{ active: !!statusText }"
          role="status"
          aria-live="polite"
        >
          {{ statusText }}
        </span>
      </div>
      <label class="search">
        <Search />
        <input
          type="search"
          aria-keyshortcuts="Control+k Meta+k"
          v-model="query"
          placeholder="搜索名称、触发词或备注"
          aria-label="搜索"
          @compositionstart="composing = true"
          @keydown="composing && $event.stopPropagation()"
          @compositionend="composing = false"
          @keydown.enter="submit"
        />
        <kbd :class="{ hidden: query }">Ctrl K</kbd>
      </label>
    </div>
    <div class="row wrap conditions" ref="box">
      <span v-if="popup" ref="plate" class="plate" />
      <button
        class="mobile"
        :aria-expanded="popup === '全部'"
        @click="show($event, '全部')"
      >
        <SlidersHorizontal />
        筛选 · {{ count }}
      </button>
      <button
        v-for="k in facets"
        :key="k"
        class="wide"
        :aria-expanded="popup === k"
        :class="{ on: f[k].length }"
        @click="show($event, k)"
      >
        {{ k }} {{ f[k][0] }}
        {{ f[k].length > 1 ? '+' + (f[k].length - 1) : '' }}
        <ChevronDown />
      </button>
      <label class="wide">
        <input type="checkbox" v-model="f.missing" />
        无预览图
      </label>
      <button v-if="count" @click="Object.assign(f, empty())">
        <X />
        清空筛选
      </button>
      <div
        v-layout="masonry"
        class="row views"
        role="group"
        aria-label="画廊布局"
      >
        <span class="plate" />
        <button
          title="网格"
          aria-label="网格"
          :aria-pressed="!masonry"
          :class="{ on: !masonry }"
          @click="masonry = false"
        >
          <LayoutGrid />
        </button>
        <button
          title="瀑布流"
          aria-label="瀑布流"
          :aria-pressed="masonry"
          :class="{ on: masonry }"
          @click="masonry = true"
        >
          <Columns3 />
        </button>
        <select aria-label="列密度" title="列密度" v-model="density">
          <option v-for="(_, name) in densities" :key="name">{{ name }}</option>
        </select>
      </div>
      <div class="row sort">
        <select aria-label="排序" v-model="f.sort">
          <option value="mtime_ns">最新修改</option>
          <option value="global_clicks">热度</option>
          <option value="name">名称</option>
          <option value="file_size">大小</option>
        </select>
        <button :title="f.asc ? '升序' : '降序'" @click="f.asc = !f.asc">
          <ArrowUp :class="{ descending: !f.asc }" />
        </button>
      </div>
      <Transition :css="false" @leave="hideMenu"
        ><div
          v-if="popup"
          class="menu"
          tabindex="-1"
          @focusout="
            (e) => {
              if (e.relatedTarget && !box?.contains(e.relatedTarget as Node))
                close()
            }
          "
        >
          <template v-for="(k, i) in facets" :key="k">
            <section v-if="popup === k || popup === '全部'">
              <strong>{{ k }}</strong>
              <label
                v-for="v in options[i]"
                :key="v"
                :class="{ on: f[k].includes(v) }"
              >
                <input type="checkbox" :value="v" v-model="f[k]" />
                <Badge v-if="k === '基模型'" :name="v" />
                <template v-else>{{ v }}</template>
              </label>
            </section>
          </template>
          <label v-if="popup === '全部'">
            <input type="checkbox" v-model="f.missing" />
            无预览图
          </label>
          <button @click="finish">完成</button>
        </div></Transition
      >
    </div>
    <small v-if="f.sort === 'global_clicks'">
      按详情点击次数统计 · 同名文件共享热度
    </small>
  </header>
</template>
