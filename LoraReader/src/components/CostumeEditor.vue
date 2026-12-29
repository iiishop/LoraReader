<script setup lang="ts">
import { computed, ref, onMounted, nextTick } from 'vue'
import { motion, canAnimate, inView } from '../composables/motion'
import { ArrowUp, ArrowDown, ImagePlus } from 'lucide-vue-next'
import { photo, type Config, type Picture, type PreviewBinding } from '../api'
import { library, scopeUncertain } from '../stores/library'
import { words } from '../stores/catalog'
import {
  costume,
  detach,
  fromNotes,
  readCostumes,
  type Costume,
} from '../utils/costumes'

const props = defineProps<{
  config: Config
  pictures: Picture[]
  locked: boolean
  ready: boolean
  initial: number
}>()
const emit = defineEmits<{
  cancel: []
  save: [
    config: Config,
    expected: Record<string, unknown>,
    versions?: Record<string, string>,
  ]
  upload: [files: FileList, bind: (binding: PreviewBinding) => void]
}>()
const original = props.config.costumes ?? null
const rows = ref(readCostumes(original, props.pictures)!)
const baseline = JSON.stringify(rows.value)
const dirty = computed(() => JSON.stringify(rows.value) !== baseline)
const selected = ref(Math.max(0, props.initial))
const row = computed(() => rows.value[selected.value])
const input = ref<HTMLInputElement>()
const addButton = ref<HTMLButtonElement>()
const files = ref<HTMLInputElement>()
const trigger = words(props.config.activation_text).join(', ')
const suggestions = fromNotes(String(props.config.notes ?? ''))
const imported = ref(false)
const byName = computed(
  () => new Map(props.pictures.map((p) => [p.filename, p])),
)
// Keep selection-time digests separate from the sidecar. A rescan can
// replace a filename while this draft is still open.
const bindings = new WeakMap<Costume, Map<string, string>>()
function versions(entry: Costume) {
  let values = bindings.get(entry)
  if (!values) {
    values = new Map<string, string>()
    bindings.set(entry, values)
  }
  return values
}
for (const entry of rows.value) {
  for (const name of entry.previews)
    versions(entry).set(name, byName.value.get(name)?.image_id ?? '')
}
// Opaque draft identities stay out of the serialized sidecar, including
// distinct slots for legacy references that all resolve to an empty name.
const identities = new WeakMap<Costume, { key: symbol; slots: symbol[] }>()
function identity(entry: Costume) {
  let id = identities.get(entry)
  if (!id) {
    id = { key: Symbol(), slots: entry.previews.map(() => Symbol()) }
    identities.set(entry, id)
  }
  return id
}
const tabs = ref<HTMLElement>()
const bound = ref<HTMLElement>()
function focusSelection() {
  nextTick(() =>
    (
      tabs.value?.querySelector<HTMLElement>('[aria-pressed=true]') ??
      addButton.value
    )?.focus(),
  )
}
function unbind(entry: Costume, i: number) {
  identity(entry).slots.splice(i, 1)
  detach(entry, i)
  nextTick(() => {
    const buttons = bound.value?.querySelectorAll<HTMLButtonElement>('.unbind')
    const next = buttons?.[Math.min(i, buttons.length - 1)]
    if (next) next.focus()
    else focusSelection()
  })
}
let guide: ReturnType<typeof motion>
function bind(entry: Costume, p: PreviewBinding, source?: HTMLElement) {
  if (scopeUncertain.value) return
  if (!rows.value.includes(entry) || entry.previews.includes(p.filename)) return
  versions(entry).set(p.filename, p.image_id)
  identity(entry).slots.push(Symbol())
  entry.previews.push(p.filename)
  if (!source) return
  guide?.kill()
  const a = source.getBoundingClientRect()
  nextTick(() => {
    const target = bound.value?.lastElementChild?.querySelector('img')
    const dialog = source.closest('dialog')
    if (
      !target ||
      !dialog ||
      row.value !== entry ||
      !canAnimate() ||
      !inView(target, dialog)
    )
      return
    const b = target.getBoundingClientRect()
    guide = motion(
      target,
      { x: a.left - b.left, y: a.top - b.top, opacity: 0.5 },
      0.18,
    )
  })
}
function matches(entry: Costume, name: string) {
  return (
    byName.value.has(name) &&
    versions(entry).get(name) === byName.value.get(name)?.image_id
  )
}
const missing = computed(() =>
  rows.value.findIndex((entry) =>
    entry.previews.some((name) => !matches(entry, name)),
  ),
)
const conflict = ref(false)
const warning = ref<HTMLElement>()
function focusName() {
  nextTick(() => {
    input.value?.focus({ preventScroll: true })
    input.value?.scrollIntoView({ block: 'center' })
  })
}
onMounted(() => {
  if (row.value) focusName()
  else addButton.value?.focus()
})
function append(entries: Costume[]) {
  selected.value = rows.value.length
  rows.value.push(...entries)
  focusName()
}
function importNotes() {
  append(suggestions)
  imported.value = true
}
function move(delta: number) {
  const i = selected.value
  const [item] = rows.value.splice(i, 1)
  selected.value += delta
  rows.value.splice(selected.value, 0, item)
  focusSelection()
}
function remove() {
  rows.value.splice(selected.value, 1)
  selected.value = Math.max(0, Math.min(selected.value, rows.value.length - 1))
  focusSelection()
}
function upload() {
  const target = row.value
  const picker = files.value!
  if (picker.files?.length) emit('upload', picker.files, (p) => bind(target, p))
  picker.value = ''
}
function showConflict() {
  conflict.value = true
  nextTick(() => warning.value?.focus())
}
function save() {
  if (!props.ready) return
  if (missing.value >= 0) {
    selected.value = missing.value
    nextTick(() =>
      bound.value
        ?.querySelector<HTMLButtonElement>('.danger ~ .unbind')
        ?.focus(),
    )
    return
  }
  if (!props.locked && dirty.value && !conflict.value)
    emit(
      'save',
      { costumes: rows.value },
      { costumes: original },
      Object.fromEntries(
        rows.value.flatMap((entry) =>
          entry.previews.map((name) => [name, versions(entry).get(name)!]),
        ),
      ),
    )
}
defineExpose({ dirty, save, showConflict, selected })
</script>
<template>
  <form class="costumes" @submit.prevent="save">
    <fieldset :disabled="locked">
      <strong>管理服装 · {{ rows.length }}</strong>
      <div v-if="!scopeUncertain" class="row wrap">
        <button ref="addButton" type="button" @click="append([costume()])">
          新增服装
        </button>
        <button
          v-if="trigger && !rows.some((c) => c.is_default)"
          type="button"
          @click="
            append([
              {
                ...costume('默认', trigger, 'activation_text'),
                is_default: true,
                is_auto_detected: true,
              },
            ])
          "
        >
          从触发词生成默认项
        </button>
        <button
          v-if="suggestions.length"
          type="button"
          :disabled="imported"
          @click="importNotes"
        >
          {{ imported ? '已追加' : '从备注追加' }} {{ suggestions.length }} 套
        </button>
      </div>
      <div
        ref="tabs"
        class="row wrap"
        :class="{ 'readonly-tabs': scopeUncertain }"
      >
        <TransitionGroup
          :css="false"
          @enter="
            (el) => motion(el.firstElementChild!, { y: -4, opacity: 0 }, 0.16)
          "
          name="draft"
        >
          <button
            v-for="(entry, i) in rows"
            :key="identity(entry).key"
            type="button"
            :aria-pressed="selected === i"
            @click="selected = i"
          >
            <span>{{ i + 1 }} · {{ entry.name || '未命名' }}</span>
          </button>
        </TransitionGroup>
      </div>
      <template v-if="row">
        <div v-if="!scopeUncertain" class="row wrap">
          <button type="button" :disabled="!selected" @click="move(-1)">
            <ArrowUp />上移
          </button>
          <button
            type="button"
            :disabled="selected === rows.length - 1"
            @click="move(1)"
          >
            <ArrowDown />下移
          </button>
          <button type="button" class="danger" @click="remove">移除此套</button>
        </div>
        <label
          >服装名称<input
            ref="input"
            :readonly="scopeUncertain"
            v-model="row.name"
        /></label>
        <label
          >服装词<textarea :readonly="scopeUncertain" v-model="row.prompt" />
        </label>
        <div ref="bound" :key="identity(row).key">
          <TransitionGroup :css="false" name="draft"
            ><div
              class="row wrap"
              v-for="(name, i) in ready ? row.previews : []"
              :key="identity(row).slots[i]"
            >
              <img
                v-if="matches(row, name)"
                class="swatch"
                :src="photo(byName.get(name)!.url, library)"
                :alt="name"
              />
              <span v-else class="danger">缺图</span>
              <button
                type="button"
                :aria-pressed="row.main_preview_index === i"
                :disabled="!matches(row, name)"
                @click="row.main_preview_index = i"
              >
                {{ row.main_preview_index === i ? '服装封面' : '设为封面' }}
              </button>
              <button type="button" class="unbind" @click="unbind(row, i)">
                解绑
              </button>
            </div>
          </TransitionGroup>
        </div>
        <strong>从模型图集选用</strong>
        <div class="strip" v-if="!scopeUncertain && pictures.length">
          <button
            v-for="p in pictures"
            :key="p.confirmation"
            type="button"
            :title="'选用 ' + p.filename"
            :disabled="row.previews.includes(p.filename)"
            @click="bind(row, p, $event.currentTarget as HTMLElement)"
          >
            <img :src="photo(p.url, library)" alt="" loading="lazy" />
            <small class="confirmed" v-if="row.previews.includes(p.filename)"
              >已选</small
            >
          </button>
        </div>
        <div class="row wrap">
          <button type="button" :disabled="!ready" @click="files?.click()">
            <ImagePlus />上传服装图
          </button>
          <input
            type="file"
            :disabled="!ready"
            hidden
            multiple
            ref="files"
            accept="image/png,image/webp"
            @change="upload"
          />
          <small>上传即加入模型图集，取消或解绑保留原图。</small>
        </div>
      </template>
      <p v-if="ready && missing >= 0 && !locked" class="danger" role="alert">
        第
        {{ missing + 1 }} 套有缺图或图片已变化，草稿已保留。请解绑后重新选图。
      </p>
      <p
        v-if="conflict && !scopeUncertain"
        class="danger"
        role="alert"
        ref="warning"
        tabindex="-1"
      >
        其他窗口已修改服装，草稿已保留。请先复制草稿，再取消修改核对最新值。
      </p>
      <div class="row wrap draft-actions">
        <small v-if="dirty">未保存</small>
        <button
          class="primary"
          :disabled="!ready || !dirty || conflict || missing >= 0"
        >
          保存服装
        </button>
        <button type="button" @click="$emit('cancel')">取消修改</button>
      </div>
    </fieldset>
  </form>
</template>

<style scoped>
/* Keep wrapped names clear of the sticky detail close button plus its gap. */
.readonly-tabs {
  padding-inline-end: 44px;
}
@media (pointer: coarse) {
  .readonly-tabs {
    padding-inline-end: 52px;
  }
}
</style>
