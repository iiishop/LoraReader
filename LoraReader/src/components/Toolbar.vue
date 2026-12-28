<script setup lang="ts">
import { computed, ref, watch, onBeforeUnmount, nextTick } from 'vue'
import {
  LayoutGrid,
  Columns3,
  Search,
  ChevronDown,
  ArrowUp,
  ArrowDown,
  X,
  SlidersHorizontal,
} from 'lucide-vue-next'
import { assets, filters as f, query, page, results } from '../stores/library'
import {
  facets,
  facet,
  supportsIllustrious,
  empty,
  type Facet,
} from '../stores/catalog'
import Badge from './Badge.vue'
import { motion, usePlate } from '../composables/motion'
import { densities, type Density } from '../galleryLayout'
const masonry = defineModel<boolean>('masonry', { required: true })
const density = defineModel<Density>('density', { required: true })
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
window.addEventListener('resize', close)
function outside(e: Event) {
  if (!box.value?.contains(e.target as Node)) close()
}
document.addEventListener('pointerdown', outside)
onBeforeUnmount(() => {
  window.removeEventListener('resize', close)
  clearTimeout(timer)
  document.removeEventListener('pointerdown', outside)
})
async function show(e: Event, key: typeof popup.value) {
  trigger.value = e.currentTarget as HTMLButtonElement
  popup.value = popup.value === key ? '' : key
  await nextTick()
  const el = box.value?.querySelector<HTMLElement>('.menu')
  if (!el) return
  if (plate.value) move(plate.value, trigger.value)
  const r = trigger.value.getBoundingClientRect()
  el.style.left =
    Math.max(8, Math.min(r.left, innerWidth - el.offsetWidth - 12)) + 'px'
  el.style.top = Math.min(innerHeight - 120, r.bottom + 4) + 'px'
  el.style.maxHeight = innerHeight - el.getBoundingClientRect().top - 10 + 'px'
  motion(el, { scale: 0.97, opacity: 0 }, 0.18)
  el.focus()
}
watch(
  count,
  () => {
    if (plate.value && trigger.value) move(plate.value, trigger.value)
  },
  { flush: 'post' },
)
const numbers = computed(() =>
  String(results.value.length).padStart(
    String(assets.value.length).length,
    ' ',
  ),
)
watch(
  numbers,
  (n, old) => {
    if (query.value === f.q && !query.value)
      digits.value?.querySelectorAll('i').forEach((el, i) => {
        if (n[i] !== old[i])
          motion(el, { yPercent: +n > +old ? 100 : -100 }, 0.14)
      })
  },
  { flush: 'post' },
)
</script>
<template>
  <header @keydown.esc="popup && !$event.isComposing && finish()">
    <div class="row title">
      <h1>{{ f.folder || (!f.recursive ? '根目录' : page) }}</h1>
      <select aria-label="目录范围" v-model="f.recursive">
        <option :value="true">包含子目录</option>
        <option :value="false">仅当前目录</option>
      </select>
      <span class="muted">
        匹配
        <b ref="digits">
          <i v-for="(d, i) in numbers" :key="i">{{ d }}</i>
        </b>
        / 全库 {{ assets.length }}
      </span>
      <label class="search">
        <Search />
        <input
          type="search"
          v-model="query"
          placeholder="搜索名称、触发词或备注"
          aria-label="搜索"
          @compositionstart="composing = true"
          @compositionend="composing = false"
          @keydown.enter="submit"
        />
        <kbd v-if="!query">Ctrl K</kbd>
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
      <div class="row views" role="group" aria-label="画廊布局">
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
          <ArrowUp v-if="f.asc" />
          <ArrowDown v-else />
        </button>
      </div>
      <div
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
      </div>
    </div>
    <small v-if="f.sort === 'global_clicks'">
      按详情点击次数统计 · 同名文件共享热度
    </small>
  </header>
</template>
