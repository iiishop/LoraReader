<script setup lang="ts">
import { ref, computed, nextTick } from 'vue'
import { ExternalLink, Pencil } from 'lucide-vue-next'
import CostumePanel from './CostumePanel.vue'
import CostumeEditor from './CostumeEditor.vue'
import type { Costume } from '../utils/costumes'
import type { Asset, Config, Picture, PreviewBinding } from '../api'
import { words, families, source, tag } from '../stores/catalog'
import { duplicate, scopeUncertain } from '../stores/library'
import Copy from './Copy.vue'

const props = defineProps<{
  costumes: Costume[] | null
  choice?: number
  asset: Asset
  locked: boolean
  ready: boolean
  pictures: Picture[]
}>()
const emit = defineEmits<{
  open: [index: number, source: HTMLElement]
  leave: []
  upload: [files: FileList, bind: (binding: PreviewBinding) => void]
  save: [
    config: Config,
    expected: Record<string, unknown>,
    versions?: Record<string, string>,
  ]
}>()
const preview = defineModel<number>('preview', { required: true })
function manage(index: number) {
  emit('leave')
  selected.value = index
  managing.value = index
}
const description = computed(() => {
  const c = props.asset.config
  return 'description' in c && typeof c.description === 'string'
    ? c.description.trim()
    : ''
})
const expanded = ref(false)
const selected = ref(0)
const managing = ref<number>()
const panel = ref<InstanceType<typeof CostumePanel>>()
const outfits = ref<InstanceType<typeof CostumeEditor>>()
function fields() {
  const c = props.asset.config
  return {
    activation_text: Array.isArray(c.activation_text)
      ? c.activation_text.join('\n')
      : String(c.activation_text ?? ''),
    notes: String(c.notes ?? ''),
    base_model: typeof c.base_model === 'string' ? c.base_model : '',
    works_in_illustrious: c.works_in_illustrious === true,
    preferred_weight: String(c.preferred_weight ?? ''),
    civitai_link: String(c.civitai_link ?? ''),
  }
}
// A gallery rescan may update props while this edit is still in progress.
let original = props.asset.config
const baseline = ref(fields())
const draft = ref({ ...baseline.value }),
  editing = ref(false),
  form = ref<HTMLFormElement>()
const dirty = computed(
  () =>
    outfits.value?.dirty ||
    (editing.value &&
      JSON.stringify(draft.value) !== JSON.stringify(baseline.value)),
)
const tokens = computed(() => words(props.asset.config.activation_text))
const conflict = ref(false)
const warning = ref<HTMLElement>()
function showConflict() {
  if (outfits.value) return outfits.value.showConflict()
  conflict.value = true
  nextTick(() => warning.value?.focus())
}
const editButton = ref<HTMLButtonElement>()
const addTrigger = ref<HTMLButtonElement>()
const linkButton = ref<HTMLButtonElement>()
const notesButton = ref<HTMLButtonElement>()
let restore = editButton
function toggleNotes() {
  if (expanded.value) notesButton.value?.focus({ preventScroll: true })
  expanded.value = !expanded.value
}
function cancel() {
  const wasEditing = editing.value
  if (outfits.value && !outfits.value.dirty)
    selected.value = outfits.value.selected
  managing.value = undefined
  if (outfits.value) nextTick(() => panel.value?.focusManage())
  conflict.value = false
  editing.value = false
  if (wasEditing) nextTick(() => (restore.value ?? editButton.value)?.focus())
  draft.value = fields()
}
function edit(field?: string | Event) {
  if (!props.ready || props.locked || props.asset.config.error) return
  const source = field instanceof Event ? field.currentTarget : null
  restore =
    source === linkButton.value
      ? linkButton
      : source === addTrigger.value
        ? addTrigger
        : editButton
  original = props.asset.config
  baseline.value = fields()
  draft.value = { ...baseline.value }
  editing.value = true
  nextTick(() => {
    const input =
      form.value?.querySelectorAll('textarea')[field === 'note' ? 1 : 0]
    input?.focus({ preventScroll: true })
    if (field === 'note')
      input?.closest('label')?.scrollIntoView({ block: 'center' })
    else form.value?.closest('dialog')?.scrollTo(0, 0)
  })
}
function save() {
  if (!props.ready || props.locked) return
  if (outfits.value) return outfits.value.save()
  if (!form.value?.reportValidity()) return
  const patch: Record<string, string | number | boolean> = {}
  const old = baseline.value
  for (const k of Object.keys(old) as (keyof typeof old)[]) {
    const v = draft.value[k]
    if (v !== old[k])
      patch[k] = k === 'preferred_weight' && v !== '' ? Number(v) : v
  }
  const expected = Object.fromEntries(
    Object.keys(patch).map((k) => [k, original[k as keyof Config] ?? null]),
  )
  conflict.value = false
  emit('save', patch, expected)
}
function saved() {
  if (outfits.value) selected.value = outfits.value.selected
  cancel()
}
defineExpose({
  selected,
  panel,
  focusCard: (source: HTMLElement) => panel.value?.focusCard(source),
  editing,
  managing,
  dirty,
  save,
  cancel,
  saved,
  edit,
  showConflict,
})
</script>
<template>
  <CostumeEditor
    v-if="managing !== undefined"
    ref="outfits"
    :config="asset.config"
    :initial="managing"
    :ready="ready"
    :pictures="pictures"
    :locked="locked"
    @cancel="cancel"
    @save="
      (patch, expected, versions) => emit('save', patch, expected, versions)
    "
    @upload="(files, bind) => emit('upload', files, bind)"
  />
  <Transition
    name="reveal"
    @before-leave="(el) => ((el as HTMLElement).inert = true)"
    ><form v-if="editing" @submit.prevent="save" ref="form">
      <fieldset :disabled="locked">
        <label>
          触发词
          <textarea
            :readonly="scopeUncertain"
            v-model="draft.activation_text"
            placeholder="逗号或换行分隔"
          />
        </label>
        <label>
          推荐权重
          <input
            inputmode="decimal"
            pattern="[+\-]?[0-9]*[.]?[0-9]+"
            maxlength="24"
            placeholder="0.8"
            :readonly="scopeUncertain"
            v-model="draft.preferred_weight"
          />
        </label>
        <label class="secondary-field">
          备注
          <textarea :readonly="scopeUncertain" v-model="draft.notes" />
        </label>
        <label>
          Civitai 链接
          <input :readonly="scopeUncertain" v-model="draft.civitai_link" />
        </label>
        <small v-if="draft.civitai_link && !source(draft.civitai_link)">
          仅可打开 Civitai 的 HTTPS 链接
        </small>
        <label>
          基模型修正
          <select v-model="draft.base_model">
            <option value="">恢复自动识别</option>
            <option
              v-if="
                baseline.base_model && !families.includes(baseline.base_model)
              "
              :value="baseline.base_model"
            >
              {{ baseline.base_model }}
            </option>
            <option v-for="v in families" :key="v">{{ v }}</option>
          </select>
        </label>
        <label class="compatibility">
          <input type="checkbox" v-model="draft.works_in_illustrious" />
          可用于 Illustrious
        </label>
        <p
          v-if="conflict && !scopeUncertain"
          role="alert"
          class="danger"
          ref="warning"
          tabindex="-1"
        >
          其他窗口已修改同一字段，草稿已保留。请先复制草稿，再取消修改核对最新值。
        </p>
        <div class="row wrap draft-actions">
          <small v-if="dirty">未保存</small
          ><button class="primary" :disabled="!ready">保存</button>
          <button type="button" @click="cancel">取消修改</button>
        </div>
      </fieldset>
    </form></Transition
  >
  <slot :editing="editing" :managing="managing !== undefined" />
  <template
    v-if="
      !scopeUncertain &&
      choice === undefined &&
      !editing &&
      managing === undefined
    "
  >
    <div class="row wrap">
      <span v-if="ready">
        推荐权重　{{ asset.config.preferred_weight ?? '默认 0.8' }}
        <small v-if="String(asset.config.preferred_weight) === '0'">
          请核对权重
        </small>
      </span>

      <Copy v-if="ready" :value="tag(asset)" label="复制标签" />
      <button
        ref="editButton"
        :disabled="!ready || locked || !!asset.config.error"
        @click="edit"
      >
        <Pencil />
        编辑
      </button>
    </div>
    <p v-if="duplicate.has(asset.name)">标签不含目录，请核对目标文件</p>
    <p class="danger" v-if="asset.config.error">侧车无法读取，请修复后重扫</p>
    <p class="danger" v-if="asset.metadata.error">模型头无法读取</p>
  </template>
  <template v-if="!scopeUncertain && !editing && managing === undefined">
    <template v-if="!scopeUncertain && choice === undefined">
      <div class="row wrap">
        <strong>触发词</strong>
        <Copy
          v-if="tokens.length"
          label="全部复制"
          :value="tokens.join(', ')"
        />
        <button
          ref="addTrigger"
          v-else
          :disabled="!ready || locked || !!asset.config.error"
          @click="edit"
        >
          添加触发词
        </button>
      </div>
      <div class="row wrap">
        <Copy
          v-for="(word, i) in tokens"
          :key="i"
          :label="word"
          :value="word"
        />
      </div>
    </template>
    <CostumePanel
      ref="panel"
      v-if="costumes"
      :rows="costumes"
      :ready="ready"
      v-model:selected="selected"
      :pictures="pictures"
      :trigger="asset.config.activation_text"
      :locked="!ready || locked || !!asset.config.error"
      :choice="choice"
      v-model:preview="preview"
      @open="(i, source) => emit('open', i, source)"
      @manage="manage"
    />
    <p v-else class="danger">服装格式异常，请先核对侧车文件。</p>
    <template v-if="!scopeUncertain && choice === undefined">
      <button
        v-if="costumes?.length"
        :aria-expanded="expanded"
        ref="notesButton"
        @click="toggleNotes"
      >
        {{ expanded ? '收起' : '展开' }}原始备注
      </button>
      <h3 v-else>备注</h3>
      <Transition
        name="reveal"
        @before-leave="(el) => ((el as HTMLElement).inert = true)"
      >
        <pre v-if="!costumes?.length || expanded">{{
          asset.config.notes || '未提供'
        }}</pre>
      </Transition>
      <template v-if="description">
        <h3>描述</h3>
        <pre>{{ description }}</pre>
      </template>
      <a
        v-if="source(asset.config.civitai_link)"
        :href="source(asset.config.civitai_link)"
        target="_blank"
        rel="noopener noreferrer"
      >
        civitai.com
        <ExternalLink />
      </a>
      <button
        ref="linkButton"
        v-else
        :disabled="!ready || locked || !!asset.config.error"
        @click="edit"
      >
        {{ asset.config.civitai_link ? '修改无效链接' : '补充链接' }}
      </button>
      <Copy
        v-if="asset.config.civitai_link"
        label="复制地址"
        :value="String(asset.config.civitai_link)"
      />
    </template>
  </template>
  <template v-if="!scopeUncertain && choice === undefined">
    <p class="muted">
      自动识别 · {{ asset.automatic.base_model }} ·
      {{ Math.round(asset.automatic.confidence * 100) }}%
      <br />
      {{ asset.automatic.model_info.join(' · ') || '未提供依据' }}
    </p>
    <p v-if="!editing && asset.config.works_in_illustrious === true">
      兼容备注 · 可用于 Illustrious
    </p>
  </template>
</template>
