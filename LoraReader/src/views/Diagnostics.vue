<script setup lang="ts">
import { computed, ref, watch, shallowRef } from 'vue'
import { Loader, RefreshCw, Images, FilePenLine, Files } from 'lucide-vue-next'
import {
  assets,
  scanned,
  scopeUncertain,
  problem,
  busy,
  scanState,
  readHealth,
  type Health,
  filters,
  reset,
  catalogRevision,
  scan,
} from '../stores/library'
import type { Asset } from '../api'
import {
  useSelection,
  rollDigits,
  vReflow,
  exitAt,
} from '../composables/motion'
import { useLatest } from '../composables/latest'
import Badge from '../components/Badge.vue'

const emit = defineEmits<{ repair: [asset: Asset, field: string] }>()
const { data: snapshot, load, clear, error, loading } = useLatest<Health>()
// The parent keys this component by library. Keep the last successful
// snapshot mounted across same-library refreshes for focus and reflow.
const data = shallowRef<Health>()
const pending = computed(
  () => loading.value || !!problem.value || !!error.value || !scanned.value,
)
const statusText = computed(() => {
  if (busy.value) {
    if (data.value) {
      return scanState.total > 0
        ? '更新中 ' + scanState.processed + ' / ' + scanState.total
        : '更新中'
    }
    return busy.value
  }
  return loading.value
    ? '正在读取体检'
    : error.value
      ? '读取失败'
      : problem.value
        ? '扫描失败'
        : '体检完成'
})
const vGroup = useSelection('[aria-pressed=true]')
const leaveRow = exitAt(-4, 0.12)
const tabs = ref<HTMLElement>()
const group = ref(0),
  limit = ref(50),
  list = ref<HTMLElement>()
// Keep names, families and sizes paired with the displayed report until its read succeeds.
const byPath = shallowRef(new Map<string, Asset>())
const distribution = computed(() =>
  Object.entries(data.value?.base_models || {}).sort((a, b) => b[1] - a[1]),
)
const total = computed(() =>
  distribution.value.reduce((sum, [, n]) => sum + n, 0),
)
const triggers = computed(() => new Set(data.value?.missing_trigger))
const notes = computed(() => new Set(data.value?.missing_note))
const groups = computed(() => [
  {
    name: '无预览图',
    icon: Images,
    rows: (data.value?.missing_preview || []).map((p) => [p]),
  },
  {
    name: '缺少信息',
    icon: FilePenLine,
    rows: [...new Set([...triggers.value, ...notes.value])].map((p) => [p]),
  },
  { name: '疑似重复', icon: Files, rows: data.value?.duplicates || [] },
])
let restoring = false,
  position = 0,
  anchor = 0,
  origin: HTMLElement | null = null
function repair(path: string, field: string) {
  const a = byPath.value.get(path)
  if (!a || !list.value || pending.value) return
  origin = document.activeElement as HTMLElement
  position = list.value.scrollTop
  anchor = [...list.value.querySelectorAll('button')].indexOf(
    origin as HTMLButtonElement,
  )
  emit('repair', a, field)
}
function restore() {
  if (busy.value || loading.value) {
    restoring = true
    return
  }
  restoring = false
  const el = list.value
  if (!el) return
  el.scrollTop = position
  const buttons = el.querySelectorAll<HTMLButtonElement>(
    'button:not(article[inert] button)',
  )
  const target =
    origin?.isConnected && !origin.closest('[inert]')
      ? origin
      : buttons[Math.min(anchor, buttons.length - 1)] || el
  target.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'nearest' })
}
watch(
  [loading, busy, data],
  () => {
    if (restoring) restore()
  },
  { flush: 'post' },
)
defineExpose({ restore })
function refresh() {
  load(readHealth)
}
watch(
  snapshot,
  (result) => {
    if (result) {
      byPath.value = new Map(assets.value.map((a) => [a.rel_path, a]))
      data.value = result
    }
  },
  { flush: 'sync' },
)
watch(
  groups,
  (current, old) => {
    tabs.value?.querySelectorAll('b').forEach((el, i) => {
      rollDigits(
        el.querySelectorAll('i'),
        String(old[i].rows.length),
        String(current[i].rows.length),
        !old.some((g) => g.rows.length),
      )
    })
  },
  { flush: 'post' },
)
watch(
  [catalogRevision, busy],
  () => {
    if (busy.value) {
      if (!data.value) clear()
    } else if (scanned.value && !problem.value) refresh()
  },
  { immediate: true },
)
watch(group, () => {
  limit.value = 50
  if (list.value) list.value.scrollTop = 0
})
function filter(name: string) {
  reset()
  filters.基模型 = [name]
}
</script>
<template>
  <section class="desk diagnostics">
    <div class="line">
      <h1>库体检</h1>
      <span class="muted" role="status">
        {{ statusText }}
        <template v-if="!pending && !busy">· {{ assets.length }} 枚</template>
      </span>
      <button
        class="push"
        :disabled="(!!busy && scanState.force) || loading"
        @click="scan(true)"
      >
        <component :is="busy ? Loader : RefreshCw" class="scan-icon" />
        重新扫描
      </button>
    </div>
    <p v-if="error" role="alert">
      未能读取体检结果 · {{ error }} {{ data ? '· 仍显示上次体检结果' : '' }}
      <button @click="refresh">重试</button>
    </p>
    <div v-if="data && scanned && !scopeUncertain" class="report">
      <section class="surface">
        <h2>基模型分布</h2>
        <p v-if="!pending && !total">未找到模型</p>
        <button
          v-for="[name, n] in distribution"
          :key="name"
          class="bar"
          @click="filter(name)"
        >
          <span>{{ name }}</span>
          <span
            >{{ n }} 枚 ·
            {{ total ? +((100 * n) / total).toFixed(1) : 0 }}%</span
          >
          <i>
            <b
              :style="{
                transform: 'scaleX(' + (total ? n / total : 0) + ')',
                transition: !total ? 'none' : undefined,
                background: 'var(--muted)',
              }"
            />
          </i>
        </button>
      </section>
      <section class="surface issues">
        <div class="line" ref="tabs" v-group="[group, data]">
          <span class="plate" />
          <button
            v-for="(g, i) in groups"
            :key="i"
            :aria-pressed="group === i"
            @click="group = i"
          >
            <component :is="g.icon" />
            {{ g.name }}
            <b
              ><i v-for="(digit, j) in String(g.rows.length)" :key="j">{{
                digit
              }}</i></b
            >{{ i === 2 ? ' 组' : ' 枚' }}
          </button>
        </div>
        <p class="muted">
          {{
            group === 2
              ? '文件大小与头部摘要相同，请自行核对文件内容。不会自动删除模型。'
              : '同一模型可能有多项问题'
          }}
        </p>
        <div
          class="findings"
          :inert="pending"
          v-reflow="data"
          tabindex="-1"
          ref="list"
        >
          <p v-if="!pending && !groups[group].rows.length">
            本次扫描未发现这类问题
          </p>
          <TransitionGroup :css="false" :key="group" @leave="leaveRow"
            ><article
              data-shift
              v-for="(paths, i) in groups[group].rows.slice(0, limit)"
              :key="paths[0]"
            >
              <strong v-if="group === 2">
                第 {{ i + 1 }} 组 · {{ paths.length }} 枚
              </strong>
              <div v-for="p in paths" :key="p" class="line finding">
                <template v-if="byPath.has(p)">
                  <component
                    :is="group === 0 ? 'button' : 'div'"
                    :class="{ 'preview-repair': group === 0 }"
                    :aria-label="group === 0 ? '补预览' : undefined"
                    :aria-description="group === 0 ? p : undefined"
                    @click="group === 0 && repair(p, 'preview')"
                  >
                    <span>
                      <strong>{{ byPath.get(p)!.base_name }}</strong>
                      <Badge :name="byPath.get(p)!.metadata.base_model" />
                      <br />
                      <code>{{ p }}</code>
                      <small v-if="group === 2">
                        · {{ byPath.get(p)!.file_size.toLocaleString() }} B
                      </small>
                    </span>
                    <span class="push" v-if="group === 0">补预览</span>
                  </component>
                  <div v-if="group !== 0" class="line push">
                    <template v-if="group === 1">
                      <button
                        v-if="triggers.has(p)"
                        title="缺触发词"
                        @click="repair(p, 'trigger')"
                      >
                        补触发词
                      </button>
                      <button
                        v-if="notes.has(p)"
                        title="缺备注"
                        @click="repair(p, 'note')"
                      >
                        补备注
                      </button>
                    </template>
                    <button v-else @click="repair(p, 'detail')">
                      查看详情
                    </button>
                  </div>
                </template>
                <template v-else>{{ p }} · 请重新扫描</template>
              </div>
            </article></TransitionGroup
          >
          <button v-if="groups[group].rows.length > limit" @click="limit += 50">
            显示更多
          </button>
        </div>
      </section>
    </div>
  </section>
</template>
