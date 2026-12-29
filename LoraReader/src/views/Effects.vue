<script setup lang="ts">
import {
  ref,
  shallowRef,
  computed,
  nextTick,
  watch,
  type ObjectDirective,
} from 'vue'
import { Images, Trash2 } from 'lucide-vue-next'
import { request, message, Failure, libraryChanged } from '../api'
import { library, scopeUncertain } from '../stores/library'
import { type Recipe, preview } from '../stores/recipe'
import { useLatest } from '../composables/latest'
import { canAnimate, motion, exitAt } from '../composables/motion'
import Layer from '../components/Layer.vue'
import Compare from './Compare.vue'
const props = defineProps<{ recipe: Recipe; disabled: boolean }>()
const emit = defineEmits<{
  busy: [boolean]
  changed: []
  updated: [revision: string]
  conflict: []
}>()
const scope = library.value,
  key = encodeURIComponent(props.recipe.id)
const { load, data, error, loading, clear } = useLatest<
  { previews: string[] } | Failure
>()
// useLatest clears data during a read. Keep keyed tiles until the receipt.
const pictures = shallowRef<string[]>([])
const hideConfirm = exitAt(0, 0.15, 0.97)
function mark(el: Element) {
  motion(el, { scale: 0.97, opacity: 0 }, 0.12)
}
// Unlike vertical member rows, a grid move can cross both columns and rows.
const positions = new Map<Element, DOMRect>()
const shifts = new WeakMap<Element, ReturnType<typeof motion>>()
const vTiles: ObjectDirective<HTMLElement, string[]> = {
  beforeUpdate(root, { value, oldValue }) {
    if (value === oldValue || !canAnimate()) return
    for (const tile of root.children)
      positions.set(tile, tile.getBoundingClientRect())
  },
  updated(root, { value, oldValue }) {
    if (value === oldValue) return
    if (!positions.size) return
    for (const tile of root.children) shifts.get(tile)?.kill()
    const moves = Array.from(root.children, (tile) => {
      const from = positions.get(tile)
      const to = tile.getBoundingClientRect()
      return { tile, from, to }
    })
    positions.clear()
    for (const { tile, from, to } of moves) {
      if (!from || to.bottom <= 0 || to.top >= innerHeight) continue
      const x = from.left - to.left,
        y = from.top - to.top
      if (x || y)
        shifts.set(tile, motion(tile, { x, y, ease: 'power2.inOut' }, 0.16))
    }
  },
}
const pending = ref(''),
  writing = ref(false),
  comparing = ref(false),
  version = computed(() => props.recipe.revision),
  input = ref<HTMLInputElement>()
const selection = ref<string[]>([]),
  feedback = ref<string[]>([])
const locked = computed(
  () => props.disabled || writing.value || loading.value || !!error.value,
)
const compareButton = ref<HTMLButtonElement>()
async function closeCompare() {
  comparing.value = false
  await nextTick()
  // Native dialog close restores focus without scrolling. A resize may have
  // moved the effects section from a sticky column into the drawer flow.
  const button = compareButton.value
  if (!button?.isConnected || comparing.value) return
  button.focus({ preventScroll: true })
  const box = button.getBoundingClientRect()
  const column = button.closest('section')!.getBoundingClientRect()
  const header = button
    .closest('.recipe-drawer')!
    .querySelector('.recipe-title')!
  const top = Math.max(0, column.top, header.getBoundingClientRect().bottom)
  const bottom = Math.min(innerHeight, column.bottom)
  if (box.top < top + 4 || box.bottom > bottom - 4)
    button.scrollIntoView({ block: 'center', behavior: 'instant' })
}
function current(path: string) {
  return path + '?revision=' + encodeURIComponent(version.value)
}
async function update(path: string, body: object, method: string) {
  const result = await request<{ revision: string }>(
    current(path),
    scope,
    body,
    method,
  )
  emit('updated', result.revision)
  await nextTick()
}
async function refresh() {
  if (scopeUncertain.value) return
  const result = await load(async () => {
    try {
      return await request<{ previews: string[] }>(
        current('combination-previews/' + key),
        scope,
      )
    } catch (e) {
      if (!libraryChanged(e) && e instanceof Failure && e.status === 409)
        return e
      throw e
    }
  })
  if (!result) {
    if (error.value) pictures.value = []
    return
  }
  if (result instanceof Failure) {
    pictures.value = []
    return emit('conflict')
  }
  pictures.value = result.previews

  selection.value = [
    ...new Set([
      ...selection.value.filter((p) => pictures.value.includes(p)),
      ...pictures.value,
    ]),
  ].slice(0, 2)
}
// A recipe PUT invalidates a pending read even before the PUT receipt
// reaches us. Never promote that read's 409 into a write conflict.
watch(
  () => props.disabled,
  (disabled) => {
    if (disabled) {
      if (loading.value) clear()
    } else if (!data.value && !writing.value) refresh()
  },
  { immediate: true },
)
function select(path: string) {
  if (selection.value.includes(path))
    selection.value = selection.value.filter((p) => p !== path)
  else selection.value = [...selection.value.slice(0, 1), path]
}
async function change(files?: FileList | null) {
  const path = pending.value
  if (scopeUncertain.value || locked.value || (!files?.length && !path)) return
  pending.value = ''
  const batch = Array.from(files || [])
  if (input.value) input.value.value = ''
  writing.value = true
  emit('busy', true)
  feedback.value = []
  try {
    if (path) {
      await update(path.slice(1), {}, 'DELETE')
      feedback.value.push('已删除 ' + filename(path))
    }
    for (const file of batch) {
      if (scopeUncertain.value) break
      const form = new FormData()
      form.append('file', file)
      try {
        await update('combination-preview/' + key, form, 'POST')
        feedback.value.push(file.name + ' · 已上传')
      } catch (e) {
        feedback.value.push(file.name + ' · ' + message(e))
        if (!(e instanceof Failure) || e.status === 409 || e.status >= 500) {
          feedback.value.push('已停止本批上传，请核对图集')
          break
        }
      }
    }
  } catch (e) {
    feedback.value.push(message(e))
  } finally {
    emit('changed')
    await refresh()

    writing.value = false
    emit('busy', false)
  }
}
function filename(path: string) {
  return decodeURIComponent(path.split('/').at(-1)!)
}
</script>
<template>
  <div
    v-if="!scopeUncertain"
    class="effects"
    @dragover.prevent
    @drop.prevent="change($event.dataTransfer?.files)"
  >
    <div class="line effects-title">
      <h2>效果图</h2>
      <button class="drop-zone push" :disabled="locked" @click="input?.click()">
        <Images />
        {{ writing ? '正在更新' : '添加效果图' }}
      </button>
      <button
        ref="compareButton"
        class="compare-trigger"
        v-if="pictures.length >= 2"
        :disabled="locked || selection.length !== 2"
        @click="comparing = true"
      >
        对比 A / B
      </button>
    </div>
    <p v-if="!pictures.length && !loading && !error" class="muted">
      点击添加或拖放 PNG / WebP 到这里
    </p>
    <input
      ref="input"
      type="file"
      accept="image/png,image/webp"
      hidden
      multiple
      @change="change(input?.files)"
    />
    <p v-if="error">
      {{ error }}
      <button @click="refresh">重试</button>
    </p>
    <div class="effects-grid" v-tiles="pictures">
      <div v-for="p in pictures" :key="p">
        <button
          :aria-pressed="selection.includes(p)"
          @click="select(p)"
          :title="filename(p)"
        >
          <img
            :src="preview(p, scope, version)"
            :alt="filename(p)"
            loading="lazy"
          />
          <Transition :css="false" @enter="mark">
            <strong v-if="selection.includes(p)" :key="selection.indexOf(p)">
              {{ selection[0] === p ? 'A' : 'B' }}
            </strong>
          </Transition>
        </button>
        <button
          class="tile-delete"
          :aria-label="'删除 ' + filename(p)"
          :title="'删除 ' + filename(p)"
          :disabled="locked || pictures.length === 1"
          @click="pending = p"
        >
          <Trash2 />
        </button>
      </div>
    </div>
    <p v-if="pictures.length === 1" class="muted">
      保留最后一张，再添加一张即可对比
    </p>
    <div role="status">
      <p v-for="(text, i) in feedback" :key="i">{{ text }}</p>
    </div>
  </div>
  <Transition :css="false" @leave="hideConfirm">
    <Layer
      v-if="!scopeUncertain && pending"
      label="删除效果图"
      @close="pending = ''"
    >
      <h2>删除 {{ filename(pending) }}？</h2>
      <p>仅删除此配方中的这张效果图，无法撤销。</p>
      <div class="line">
        <button autofocus @click="pending = ''">取消</button>
        <button class="danger" @click="change()">确认删除</button>
      </div>
    </Layer>
  </Transition>
  <Compare
    v-if="!scopeUncertain && comparing"
    v-model="selection"
    :pictures="pictures"
    :version="version"
    @close="closeCompare"
  />
</template>
