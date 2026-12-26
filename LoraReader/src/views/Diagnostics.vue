<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { RefreshCw, Images, FilePenLine, Files } from 'lucide-vue-next'
import {
  assets,
  busy,
  library,
  filters,
  reset,
  revision,
  scan,
} from '../stores/library'
import { request, type Asset } from '../api'
import { useLatest } from '../composables/latest'
import Badge, { style } from '../components/Badge.vue'

type Health = {
  base_models: Record<string, number>
  missing_preview: string[]
  missing_trigger: string[]
  missing_note: string[]
  duplicates: string[][]
}
const emit = defineEmits<{ repair: [asset: Asset, field: string] }>()
const { data, load, error, loading } = useLatest<Health>()
const group = ref(0),
  limit = ref(50),
  list = ref<HTMLElement>()
const byPath = computed(() => new Map(assets.value.map((a) => [a.rel_path, a])))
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
  if (!a || !list.value || busy.value) return
  origin = document.activeElement as HTMLElement
  position = list.value.scrollTop
  anchor = [...list.value.querySelectorAll('button')].indexOf(
    origin as HTMLButtonElement,
  )
  emit('repair', a, field)
}
function restore() {
  if (loading.value) {
    restoring = true
    return
  }
  restoring = false
  const el = list.value
  if (!el) return
  el.scrollTop = position
  const buttons = el.querySelectorAll('button')
  const target = origin?.isConnected
    ? origin
    : buttons[Math.min(anchor, buttons.length - 1)] || el
  target.focus({ preventScroll: true })
  target.scrollIntoView({ block: 'nearest' })
}
watch(
  loading,
  () => {
    if (restoring) restore()
  },
  { flush: 'post' },
)
defineExpose({ restore })
function refresh() {
  load(() => request<Health>('health', library.value))
}
watch(revision, refresh, { immediate: true })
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
  <section class="desk">
    <div class="line">
      <h1>库体检</h1>
      <span class="muted" role="status">
        {{
          busy || (loading ? '正在读取' : error ? '读取失败' : '最近扫描完成')
        }}
        · {{ assets.length }} 枚
      </span>
      <button class="push" :disabled="!!busy || loading" @click="scan(true)">
        <RefreshCw />
        重新扫描
      </button>
    </div>
    <p v-if="error" role="alert">
      未能读取体检结果 · {{ error }}
      <button @click="refresh">重试</button>
    </p>
    <div v-else-if="data" class="report">
      <section class="surface">
        <h2>基模型分布</h2>
        <p v-if="!total">未找到模型</p>
        <button
          v-for="[name, n] in distribution"
          :key="name"
          class="bar"
          @click="filter(name)"
        >
          <span>{{ name }}</span>
          <span>{{ n }} 枚 · {{ +((100 * n) / total).toFixed(1) }}%</span>
          <i>
            <b
              :style="{
                width: (100 * n) / total + '%',
                background: style(name).color,
              }"
            />
          </i>
        </button>
      </section>
      <section class="surface issues">
        <div class="line">
          <button
            v-for="(g, i) in groups"
            :key="i"
            :aria-pressed="group === i"
            @click="group = i"
          >
            <component :is="g.icon" />
            {{ g.name }} {{ g.rows.length }}{{ i === 2 ? ' 组' : '' }}
          </button>
        </div>
        <p class="muted">
          {{
            group === 2
              ? '文件大小与头部摘要相同，请自行核对文件内容。不会自动删除模型。'
              : '同一模型可能有多项问题'
          }}
        </p>
        <div class="findings" tabindex="-1" ref="list">
          <p v-if="!groups[group].rows.length">本次扫描未发现这类问题</p>
          <article
            v-for="(paths, i) in groups[group].rows.slice(0, limit)"
            :key="paths[0]"
          >
            <strong v-if="group === 2">
              第 {{ i + 1 }} 组 · {{ paths.length }} 枚
            </strong>
            <div v-for="p in paths" :key="p" class="line finding">
              <template v-if="byPath.has(p)">
                <div>
                  <strong>{{ byPath.get(p)!.base_name }}</strong>
                  <Badge :name="byPath.get(p)!.metadata.base_model" />
                  <br />
                  <code>{{ p }}</code>
                  <small v-if="group === 2">
                    · {{ byPath.get(p)!.file_size.toLocaleString() }} B
                  </small>
                </div>
                <div class="line push">
                  <button v-if="group === 0" @click="repair(p, 'preview')">
                    补预览
                  </button>
                  <template v-else-if="group === 1">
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
                  <button v-else @click="repair(p, 'detail')">查看详情</button>
                </div>
              </template>
              <template v-else>{{ p }} · 请重新扫描</template>
            </div>
          </article>
          <button v-if="groups[group].rows.length > limit" @click="limit += 50">
            显示更多
          </button>
        </div>
      </section>
    </div>
  </section>
</template>
