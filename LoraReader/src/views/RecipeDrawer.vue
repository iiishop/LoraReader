<script setup lang="ts">
import {
  ref,
  computed,
  shallowRef,
  onBeforeUnmount,
  nextTick,
  watch,
} from 'vue'
import {
  ChevronUp,
  ChevronDown,
  X,
  Plus,
  Undo2,
  Trash2,
  ImageOff,
} from 'lucide-vue-next'
import { exitAt, motion, useSelection, vReflow } from '../composables/motion'
import Layer from '../components/Layer.vue'
import Weight from '../components/Weight.vue'
import Copy from '../components/Copy.vue'
import Badge from '../components/Badge.vue'
import Effects from './Effects.vue'
import {
  build,
  resolve,
  member,
  title,
  valid,
  compatibility,
  type Recipe,
  type Member,
} from '../stores/recipe'
import {
  assets,
  duplicate,
  library,
  revision,
  scopeUncertain,
  useDraftProtection,
} from '../stores/library'
import { words } from '../stores/catalog'
import {
  request,
  message,
  libraryChanged,
  Failure,
  photo,
  type Asset,
} from '../api'

const props = defineProps<{ recipe: Recipe | null }>()
const emit = defineEmits<{ close: [changed: boolean, id?: string] }>()
const scope = library.value,
  clientId = crypto.randomUUID()
const index = new Map(assets.value.map((a) => [a.rel_path, a]))
const saved = shallowRef(props.recipe)
const name = ref(saved.value?.name ?? ''),
  scene = ref(saved.value?.positive_prompt ?? ''),
  negative = ref(saved.value?.negative_prompt ?? ''),
  note = ref(saved.value?.note ?? '')
const original = ref(!!saved.value && saved.value.prompt_mode !== 'separate')
const rows = ref<Member[]>(
  saved.value?.loras.map((m) => resolve(m, index)) || [],
)
// Missing and repeated legacy paths still represent distinct draft rows.
const keys = new WeakMap<Member, number>()
let serial = 0
function rowKey(row: Member) {
  if (!keys.has(row)) keys.set(row, ++serial)
  return keys.get(row)!
}
const order = computed(() => rows.value.map(rowKey).join(','))
const join = ref<HTMLButtonElement>()
const pickerOrigin = shallowRef<HTMLElement>()
const members = ref<HTMLElement>()
function focusRow(i: number) {
  nextTick(() => {
    const row = members.value?.querySelectorAll<HTMLElement>('.member')[i]
    ;(row ?? join.value)?.focus()
  })
}
const vFormat = useSelection('[aria-pressed="true"]')
function alignFormat(event: MouseEvent) {
  const root = event.currentTarget as HTMLElement
  const [web, list] = root.querySelectorAll('button')
  root.toggleAttribute('data-snap', web.offsetTop !== list.offsetTop)
}
const hidePicker = exitAt(-4, 0.12)
const hideConfirm = exitAt(0, 0.15, 0.97)
function reveal(el: Element) {
  motion(el, { y: -4, opacity: 0 }, 0.16)
}
function showRisk(el: Element) {
  motion(el, { y: -4, opacity: 0 }, 0.12)
}
function enterMember(el: Element) {
  const rect = el.getBoundingClientRect()
  if (rect.top < innerHeight && rect.bottom > 0) reveal(el)
}
const removed = ref<{ row: Member; i: number }>()
const search = ref(''),
  picker = ref(!rows.value.length),
  relink = ref<Member>(),
  searchField = ref<HTMLInputElement>(),
  limit = ref(40)
const selected = computed(
  () => new Set(rows.value.map((m) => m.asset?.rel_path)),
)
const problems = computed(() => {
  const seen = new Set<string>()
  return rows.value.map(({ asset, value }) => {
    if (!asset) return '成员失联'
    if (seen.has(asset.rel_path)) return '重复成员'
    seen.add(asset.rel_path)
    return valid(value) ? '' : '权重无效'
  })
})
const firstProblem = computed(() => problems.value.findIndex(Boolean))
const results = computed(() =>
  assets.value.filter((a) =>
    [a.rel_path, ...words(a.config.activation_text)]
      .join(' ')
      .toLowerCase()
      .includes(search.value.trim().toLowerCase()),
  ),
)
watch(search, () => (limit.value = 40))
function choose(m?: Member) {
  pickerOrigin.value = document.activeElement as HTMLElement
  relink.value = m
  picker.value = true
  search.value = ''
  nextTick(() => searchField.value?.focus())
}
function donePicking() {
  picker.value = false
  relink.value = undefined
  const origin = pickerOrigin.value
  nextTick(() => (origin?.isConnected ? origin : join.value)?.focus())
}
function conflictOnImage() {
  changed.value = true
  conflict.value = true
  issue.value = '请重新打开核对配方和图集'
}
function add(a: Asset) {
  if (selected.value.has(a.rel_path)) return
  if (relink.value) {
    focusRow(rows.value.indexOf(relink.value))
    relink.value.asset = a
    relink.value = undefined
    picker.value = false
  } else rows.value.push(member(a))
}
function remove(i: number) {
  const row = rows.value.splice(i, 1)[0]
  if (row === relink.value) relink.value = undefined
  removed.value = { row, i }
  focusRow(Math.min(i, rows.value.length - 1))
}
function undo() {
  const item = removed.value
  if (!item || (item.row.asset && selected.value.has(item.row.asset.rel_path)))
    return
  rows.value.splice(item.i, 0, item.row)
  removed.value = undefined
  focusRow(rows.value.indexOf(item.row))
}
function move(i: number, d: number) {
  rows.value.splice(i + d, 0, rows.value.splice(i, 1)[0])
  focusRow(i + d)
}
const comfy = ref(false),
  output = computed(() =>
    build(rows.value, scene.value, negative.value, original.value),
  )
const prompt = computed(() =>
  comfy.value ? output.value.list : output.value.web,
)
const risk = computed(() => compatibility(rows.value))
const ambiguous = computed(() =>
  rows.value.some((m) => m.asset && duplicate.value.has(m.asset.name)),
)
const writing = ref(false),
  effectsBusy = ref(false),
  changed = ref(false),
  issue = ref(''),
  conflict = ref(false),
  discard = ref(false)
const confirming = ref(false),
  deleting = ref(false)
const locked = computed(
  () => writing.value || effectsBusy.value || deleting.value,
)
async function deleteRecipe() {
  const target = saved.value
  if (
    scopeUncertain.value ||
    !confirming.value ||
    !target ||
    locked.value ||
    conflict.value ||
    scope !== library.value
  )
    return
  deleting.value = true
  issue.value = ''
  try {
    await request(
      'lora-combinations/' +
        encodeURIComponent(target.id) +
        '?revision=' +
        encodeURIComponent(target.revision),
      scope,
      undefined,
      'DELETE',
    )
    if (!scopeUncertain.value && scope === library.value) emit('close', true)
  } catch (e) {
    if (scopeUncertain.value || scope !== library.value) return
    changed.value = true
    conflict.value = true
    issue.value = '删除未确认 · ' + message(e)
  } finally {
    deleting.value = false
    confirming.value = false
  }
}
const signature = computed(() =>
  JSON.stringify([
    name.value,
    scene.value,
    negative.value,
    note.value,
    original.value,
    rows.value.map((m) => [m.asset?.rel_path, m.value, m.source?.source_index]),
  ]),
)
const baseline = ref(signature.value),
  dirty = computed(() => baseline.value !== signature.value)
useDraftProtection(() => dirty.value || locked.value)
const scopeAlert = ref<HTMLElement>()
watch(scopeUncertain, (invalid) => {
  if (!invalid) return
  confirming.value = picker.value = discard.value = false
  nextTick(() => scopeAlert.value?.focus())
})
const saveStatus = computed(() => {
  if (scopeUncertain.value) return '无法保存'
  if (writing.value) return '保存中'
  if (conflict.value) return '请重新读取'
  if (issue.value && dirty.value) return '重试保存'
  return dirty.value || !saved.value ? '未保存' : '已保存'
})
const canSave = computed(
  () =>
    !scopeUncertain.value &&
    !!name.value.trim() &&
    !!prompt.value &&
    dirty.value &&
    !locked.value &&
    !conflict.value,
)
function finish() {
  emit('close', changed.value, saved.value?.id)
}
function close() {
  if (locked.value) return
  if (dirty.value) discard.value = true
  else finish()
}
// After a nested dialog consumes user activation, Chromium may send a
// non-cancelable cancel. Keep the drawer open while asking about edits.
function drawerEscape(e: KeyboardEvent) {
  const target = e.target as HTMLElement
  if (
    e.defaultPrevented ||
    e.isComposing ||
    target.closest('dialog') !== e.currentTarget ||
    (target instanceof HTMLInputElement &&
      target.type === 'search' &&
      target.value)
  )
    return
  e.preventDefault()
  if (!e.repeat) close()
}
function unload(e: BeforeUnloadEvent) {
  if (dirty.value || locked.value) {
    e.preventDefault()
    e.returnValue = ''
  }
}
window.addEventListener('beforeunload', unload)
onBeforeUnmount(() => window.removeEventListener('beforeunload', unload))
function accept(result: Recipe) {
  // Reconcile by library path so a save doesn't replay every row's entrance.
  const prior = new Map(rows.value.map((row) => [row.asset?.rel_path, row]))
  saved.value = result
  rows.value = result.loras.map((source) => {
    const next = resolve(source, index)
    const current = next.asset && prior.get(next.asset.rel_path)
    if (!current) return next
    prior.delete(current.asset?.rel_path)
    return Object.assign(current, next)
  })
  baseline.value = signature.value
  removed.value = undefined
}
async function save() {
  if (!canSave.value) return
  writing.value = true
  issue.value = ''
  const prior = saved.value
  const body = {
    ...(!prior ? { client_id: clientId } : {}),
    name: name.value,
    positive_prompt: scene.value,
    negative_prompt: negative.value,
    note: note.value,
    prompt_mode: original.value ? prior?.prompt_mode : 'separate',
    revision: prior?.revision,
    loras: rows.value.map((m) => ({
      name: m.asset!.name,
      relative_path: m.asset!.relative_path,
      rel_path: m.asset!.rel_path,
      source_index: m.source?.source_index,
      weight:
        m.source &&
        valid(String(m.source.weight)) &&
        Number(m.source.weight) === Number(m.value)
          ? undefined
          : Number(m.value),
    })),
  }
  try {
    const result = await request<Recipe>(
      'lora-combinations' + (prior ? '/' + encodeURIComponent(prior.id) : ''),
      scope,
      body,
      prior ? 'PUT' : 'POST',
    )
    if (scopeUncertain.value || scope !== library.value) return
    accept(result)
    changed.value = true
  } catch (e) {
    if (scopeUncertain.value || libraryChanged(e)) return
    issue.value = message(e)
    conflict.value = e instanceof Failure && e.status === 409
    // A lost POST receipt must not create a second recipe on retry.
    if (!prior && (!(e instanceof Failure) || e.status >= 500)) {
      conflict.value = true
      try {
        const all = await request<Recipe[]>('lora-combinations', scope)
        const recovered = all.find((r) => r.client_id === clientId)
        if (recovered) {
          if (scopeUncertain.value || scope !== library.value) return
          accept(recovered)
          conflict.value = false
          issue.value = ''
        } else conflict.value = false
      } catch {
        issue.value = '未能确认是否已创建，恢复连接后请重新读取配方'
      }
    }
    changed.value = true
  } finally {
    writing.value = false
  }
}
const top = ref<HTMLElement>(),
  bottom = ref<HTMLElement>()
</script>
<template>
  <Layer
    kind="drawer"
    class="recipe-drawer"
    label="配方工作台"
    @keydown.esc="drawerEscape"
    @close="close"
  >
    <div class="line recipe-title">
      <input
        autofocus
        aria-label="配方名称"
        placeholder="配方名称"
        :disabled="writing"
        :readonly="scopeUncertain"
        v-model="name"
      />
      <small role="status">{{ saveStatus }}</small>
      <div class="line recipe-actions">
        <button
          class="primary"
          :aria-busy="writing"
          :title="!name.trim() ? '请填写配方名称' : undefined"
          :disabled="!canSave"
          @click="save"
        >
          保存配方
        </button>
        <button title="关闭配方" :disabled="locked" @click="close">
          <X />
        </button>
      </div>
    </div>
    <p
      v-if="scopeUncertain"
      role="alert"
      tabindex="-1"
      ref="scopeAlert"
      class="danger"
    >
      其他窗口已切换目录，无法保存。请复制草稿后关闭配方。
    </p>
    <p v-else-if="issue" role="alert" class="danger">
      {{ issue }} · 草稿已保留
      <button v-if="conflict" @click="close">关闭并重新读取</button>
    </p>
    <div class="recipe-columns">
      <fieldset :disabled="writing">
        <div class="line">
          <h2 ref="top" tabindex="-1">配方成员 · {{ rows.length }}</h2>
          <button v-if="!scopeUncertain" class="jump" @click="bottom?.focus()">
            跳到复制预览
          </button>
          <button
            ref="join"
            :disabled="scopeUncertain"
            class="push"
            :aria-expanded="picker"
            @click="choose()"
          >
            <Plus />
            加入 LoRA
          </button>
        </div>
        <Transition :css="false" @enter="reveal" @leave="hidePicker">
          <div class="picker" v-if="picker">
            <div class="line">
              <input
                type="search"
                ref="searchField"
                v-model="search"
                :placeholder="
                  relink
                    ? '重新关联 ' + title(relink)
                    : '搜索名称、触发词或路径'
                "
                aria-label="搜索 LoRA"
              />
              <button @click="donePicking">完成</button>
            </div>
            <div class="matches">
              <button
                v-for="a in results.slice(0, limit)"
                :key="a.rel_path"
                :disabled="selected.has(a.rel_path)"
                @click="add(a)"
              >
                <span>{{ a.rel_path }}</span>
                <Badge :name="a.metadata.base_model" />
                <small class="push">
                  {{
                    selected.has(a.rel_path)
                      ? '已加入'
                      : relink
                        ? '重新关联'
                        : '加入'
                  }}
                </small>
              </button>
              <button v-if="results.length > limit" @click="limit += 40">
                显示更多
              </button>
              <p v-if="!results.length">
                {{
                  assets.length
                    ? '没有匹配的 LoRA'
                    : '请先在设置中选择有模型的目录'
                }}
              </p>
            </div>
          </div>
        </Transition>
        <div ref="members" v-reflow="order">
          <TransitionGroup :css="false" @enter="enterMember">
            <article
              v-for="(m, i) in rows"
              :key="rowKey(m)"
              data-shift
              tabindex="-1"
              class="member"
            >
              <div class="line">
                <img
                  v-if="!scopeUncertain && m.asset?.covers.length"
                  :src="photo(m.asset.covers[0], scope, revision)"
                  alt=""
                />
                <ImageOff v-else />
                <div class="grow">
                  <strong>{{ title(m) }}</strong>
                  <Badge v-if="m.asset" :name="m.asset.metadata.base_model" />
                  <small v-if="m.asset && duplicate.has(m.asset.name)">
                    {{ m.asset.rel_path }}
                  </small>
                  <small v-if="!scopeUncertain">
                    {{
                      words(m.asset?.config.activation_text).join(', ') ||
                      '未设触发词'
                    }}
                  </small>
                  <template v-if="!m.asset || problems[i] === '重复成员'">
                    <small class="risk">{{ problems[i] }}</small>
                    <button :disabled="scopeUncertain" @click="choose(m)">
                      重新关联
                    </button>
                  </template>
                </div>
                <div v-if="!scopeUncertain" class="line member-actions">
                  <button
                    :title="'上移 ' + title(m)"
                    :disabled="!i"
                    @click="move(i, -1)"
                  >
                    <ChevronUp />
                  </button>
                  <button
                    :title="'下移 ' + title(m)"
                    :disabled="i === rows.length - 1"
                    @click="move(i, 1)"
                  >
                    <ChevronDown />
                  </button>
                  <button :aria-label="'移除 ' + title(m)" @click="remove(i)">
                    移除
                  </button>
                </div>
              </div>
              <small
                v-if="m.source && !valid(String(m.source.weight ?? ''))"
                class="risk"
              >
                旧权重 · {{ m.source.weight ?? '未设置' }}，请明确调整
              </small>
              <label v-if="scopeUncertain" class="weight line">
                权重
                <input
                  readonly
                  inputmode="decimal"
                  :aria-label="title(m) + ' 精调'"
                  :value="m.value"
                />
              </label>
              <Weight v-else v-model="m.value" :name="title(m)" />
            </article>
          </TransitionGroup>
        </div>
        <button
          v-if="removed && !scopeUncertain"
          :disabled="
            !!removed.row.asset && selected.has(removed.row.asset.rel_path)
          "
          @click="undo"
        >
          <Undo2 />
          撤销移除 {{ title(removed.row) }}
        </button>
        <div class="texts">
          <template v-if="!scopeUncertain">
            <h3>自动触发词</h3>
            <p class="muted">{{ output.tokens || '暂无触发词' }}</p>
          </template>
          <label>
            {{ original ? '原正向文本' : '公共场景' }}
            <textarea
              :readonly="scopeUncertain"
              v-model="scene"
              placeholder="例如 blue hour"
            />
          </label>
          <label v-if="saved && saved.prompt_mode !== 'separate'">
            <input
              type="checkbox"
              :disabled="scopeUncertain"
              :checked="!original"
              @change="original = !original"
            />
            在原文前汇总触发词，请先整理重复词
          </label>
          <label>
            负向提示词
            <textarea :readonly="scopeUncertain" v-model="negative" />
          </label>
          <label>
            备注
            <textarea :readonly="scopeUncertain" v-model="note" />
          </label>
        </div>
        <button
          v-if="saved"
          class="danger"
          title="删除配方"
          aria-label="删除配方"
          :disabled="scopeUncertain || locked || conflict"
          @click="confirming = true"
        >
          <Trash2 /> 删除配方
        </button>
      </fieldset>
      <section>
        <div v-if="!scopeUncertain" class="line">
          <h2 ref="bottom" tabindex="-1">复制预览</h2>
          <button class="jump" @click="top?.focus()">返回配方成员</button>
        </div>
        <div class="output" v-if="!scopeUncertain">
          <div
            class="line formats"
            v-format="comfy"
            @click.capture="alignFormat"
          >
            <span class="plate" aria-hidden="true"></span>
            <button :aria-pressed="!comfy" @click="comfy = false">WebUI</button>
            <button :aria-pressed="comfy" @click="comfy = true">
              ComfyUI 清单
            </button>
          </div>
          <p v-if="comfy" class="muted">供手动填写节点，无法直接导入工作流</p>
          <Transition :css="false" @enter="showRisk">
            <p v-if="/核对/.test(risk)" :key="risk" class="risk">{{ risk }}</p>
            <p v-else class="muted">{{ risk }}</p>
          </Transition>
          <Transition :css="false" @enter="showRisk">
            <p class="risk" v-if="ambiguous">标签不含目录，请核对同名文件</p>
          </Transition>
          <pre v-if="prompt">{{ prompt }}</pre>
          <button
            v-else-if="firstProblem >= 0"
            class="risk"
            @click="focusRow(firstProblem)"
          >
            定位第 {{ firstProblem + 1 }} 项 · {{ problems[firstProblem] }}
          </button>
          <p v-else>加入 LoRA 后生成提示词</p>
          <div class="line">
            <Copy
              class="primary"
              :aria-busy="writing"
              :key="String(comfy)"
              :disabled="!prompt"
              :label="comfy ? '复制清单' : '复制 WebUI'"
              :value="prompt"
            />
            <Copy v-if="negative" label="复制负向" :value="negative" />
          </div>
        </div>
        <Effects
          v-if="saved"
          :recipe="saved"
          :disabled="scopeUncertain || writing || conflict"
          @updated="saved = { ...saved, revision: $event }"
          @conflict="conflictOnImage"
          @busy="effectsBusy = $event"
          @changed="changed = true"
        />
        <template v-else-if="!scopeUncertain">
          <h2>效果图</h2>
          <p class="muted">保存配方后添加效果图</p>
        </template>
      </section>
    </div>
    <Transition :css="false" @leave="hideConfirm">
      <Layer
        v-if="confirming && saved"
        label="确认删除配方"
        @close="!deleting && (confirming = false)"
      >
        <h2>删除「{{ saved.name || '未命名配方' }}」？</h2>
        <p>配方和配方目录内的效果图将永久删除。LoRA 模型和模型预览图会保留。</p>
        <p v-if="dirty" class="danger">未保存的修改也会丢失。</p>
        <div class="line">
          <button autofocus :disabled="deleting" @click="confirming = false">
            取消
          </button>
          <button class="danger" :disabled="deleting" @click="deleteRecipe">
            {{ deleting ? '删除中' : '确认删除' }}
          </button>
        </div>
      </Layer>
    </Transition>
    <Transition :css="false" @leave="hideConfirm">
      <Layer v-if="discard" label="未保存的配方" @close="discard = false">
        <h2>放弃未保存的修改？</h2>
        <p>已上传或删除的效果图不会还原。</p>
        <div class="line">
          <button autofocus @click="discard = false">
            {{ scopeUncertain ? '返回草稿' : '继续编辑' }}
          </button>
          <button class="danger" @click="finish">放弃修改</button>
        </div>
      </Layer>
    </Transition>
  </Layer>
</template>
