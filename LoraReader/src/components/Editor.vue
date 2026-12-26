<script setup lang="ts">
import { ref, computed, nextTick } from 'vue'
import { ExternalLink, Pencil } from 'lucide-vue-next'
import type { Asset, Config } from '../api'
import { words, families, source, tag } from '../stores/catalog'
import { duplicate } from '../stores/library'
import Copy from './Copy.vue'
import Badge from './Badge.vue'
const props = defineProps<{ asset: Asset; locked: boolean }>()
const emit = defineEmits<{
  save: [config: Config, expected: Record<string, unknown>]
}>()
function fields() {
  const c = props.asset.config
  return {
    activation_text: Array.isArray(c.activation_text)
      ? c.activation_text.join('\n')
      : String(c.activation_text ?? ''),
    notes: String(c.notes ?? ''),
    base_model: c.base_model || '',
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
    editing.value &&
    JSON.stringify(draft.value) !== JSON.stringify(baseline.value),
)
const tokens = computed(() => words(props.asset.config.activation_text))
const conflict = ref(false)
const warning = ref<HTMLElement>()
function showConflict() {
  conflict.value = true
  nextTick(() => warning.value?.scrollIntoView({ block: 'center' }))
}
function cancel() {
  conflict.value = false
  editing.value = false
  draft.value = fields()
}
function edit(field?: string | Event) {
  if (props.asset.config.error) return
  original = props.asset.config
  baseline.value = fields()
  draft.value = { ...baseline.value }
  editing.value = true
  nextTick(() => {
    const input =
      form.value?.querySelectorAll('textarea')[field === 'note' ? 1 : 0]
    input?.focus({ preventScroll: true })
    input?.closest('label')?.scrollIntoView({ block: 'center' })
  })
}
function save() {
  if (!form.value?.reportValidity()) return
  const patch: Record<string, string | number> = {}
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
defineExpose({ dirty, save, cancel, edit, showConflict })
</script>
<template>
  <div class="row wrap">
    <Badge :name="asset.metadata.base_model" />
    <span v-if="!asset.metadata.confidence">待核对</span>
    <Copy :value="tag(asset)" label="复制标签" />
    <button
      v-if="!editing"
      :disabled="locked || !!asset.config.error"
      @click="edit"
    >
      <Pencil />
      编辑
    </button>
  </div>
  <p v-if="duplicate.has(asset.name)">标签不含目录，请核对目标文件</p>
  <p class="danger" v-if="asset.config.error">侧车无法读取，请修复后重扫</p>
  <p class="danger" v-if="asset.metadata.error">模型头无法读取</p>
  <form v-if="editing" @submit.prevent="save" ref="form">
    <fieldset :disabled="locked">
      <strong>{{ dirty ? '未保存' : '编辑信息' }}</strong>
      <label>
        触发词
        <textarea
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
          v-model="draft.preferred_weight"
        />
      </label>
      <label>
        备注
        <textarea v-model="draft.notes" />
      </label>
      <label>
        Civitai 链接
        <input v-model="draft.civitai_link" />
      </label>
      <small v-if="draft.civitai_link && !source(draft.civitai_link)">
        仅可打开 Civitai 的 HTTPS 链接
      </small>
      <label>
        基模型修正
        <select v-model="draft.base_model">
          <option value="">恢复自动识别</option>
          <option v-for="v in families" :key="v">{{ v }}</option>
        </select>
      </label>
      <p v-if="conflict" role="alert" class="danger" ref="warning">
        其他窗口已修改同一字段，草稿已保留。请先复制草稿，再取消修改核对最新值。
      </p>
      <button class="primary">保存</button>
      <button type="button" @click="cancel">取消修改</button>
    </fieldset>
  </form>
  <template v-else>
    <p>
      推荐权重　{{ asset.config.preferred_weight ?? '默认 0.8' }}
      <small v-if="String(asset.config.preferred_weight) === '0'">
        请核对权重
      </small>
    </p>
    <div class="row wrap">
      <strong>触发词</strong>
      <Copy v-if="tokens.length" label="全部复制" :value="tokens.join(', ')" />
      <button v-else :disabled="locked || !!asset.config.error" @click="edit">
        添加触发词
      </button>
    </div>
    <div class="row wrap">
      <Copy v-for="(word, i) in tokens" :key="i" :label="word" :value="word" />
    </div>
    <h3>备注</h3>
    <pre>{{ asset.config.notes || '未提供' }}</pre>
    <a
      v-if="source(asset.config.civitai_link)"
      :href="source(asset.config.civitai_link)"
      target="_blank"
      rel="noopener noreferrer"
    >
      civitai.com
      <ExternalLink />
    </a>
    <button v-else :disabled="locked || !!asset.config.error" @click="edit">
      {{ asset.config.civitai_link ? '修改无效链接' : '补充链接' }}
    </button>
    <Copy
      v-if="asset.config.civitai_link"
      label="复制地址"
      :value="String(asset.config.civitai_link)"
    />
  </template>
  <p class="muted">
    自动识别 · {{ asset.automatic.base_model }} ·
    {{ Math.round(asset.automatic.confidence * 100) }}%
    <br />
    {{ asset.automatic.model_info.join(' · ') || '未提供依据' }}
  </p>
  <p v-if="asset.config.works_in_illustrious">兼容备注 · 可用于 Illustrious</p>
</template>
