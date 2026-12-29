<script setup lang="ts">
import { computed, ref, shallowRef, nextTick, watch } from 'vue'
import { Plus, Layers } from 'lucide-vue-next'
import {
  assets,
  library,
  catalogRevision,
  scanState,
  protectedDraft,
  scopeUncertain,
} from '../stores/library'
import { useLatest } from '../composables/latest'
import { request } from '../api'
import {
  compatibility,
  resolve,
  title,
  preview,
  type Recipe,
} from '../stores/recipe'
import { leave } from '../composables/motion'
import RecipeDrawer from './RecipeDrawer.vue'

const { data: latest, loading, error, load, clear } = useLatest<Recipe[]>()
// Keep the last loaded recipes mounted across background scan refreshes so
// finishing a scan never flashes or disrupts the user's recipe view.
const data = shallowRef<Recipe[]>()
watch(
  latest,
  (result) => {
    if (result !== undefined) data.value = result
  },
  { flush: 'sync' },
)
const edit = shallowRef<Recipe | null>(),
  create = ref<HTMLButtonElement>(),
  origin = ref<HTMLButtonElement>()
const index = computed(() => new Map(assets.value.map((a) => [a.rel_path, a])))
const cards = computed(() =>
  (data.value || []).map((recipe) => {
    const rows = recipe.loras.map((m) => resolve(m, index.value))
    return {
      recipe,
      summary:
        rows.slice(0, 2).map(title).join('、') +
        (rows.length > 2 ? ' · 另 ' + (rows.length - 2) + ' 枚' : ''),
      risk: (rows.some((m) => !m.asset) ? '失联 · ' : '') + compatibility(rows),
    }
  }),
)
function refresh(keepExisting = false) {
  if (scopeUncertain.value) {
    data.value = undefined
    return clear()
  }
  if (!keepExisting) data.value = undefined
  const headers =
    !scanState.active && scanState.lastCompletedJobId
      ? { 'X-Scan-Job': scanState.lastCompletedJobId }
      : undefined
  return load(() =>
    request<Recipe[]>(
      'lora-combinations',
      library.value,
      undefined,
      'GET',
      undefined,
      headers,
    ),
  )
}
watch([catalogRevision, scopeUncertain], () => refresh(true), {
  immediate: true,
})
watch([scopeUncertain, protectedDraft], ([invalid, protectedEdit]) => {
  if (invalid && !protectedEdit) edit.value = undefined
})
function retire(el: Element, done: () => void) {
  if (scopeUncertain.value) done()
  else leave(el, done)
}
let session = 0
function open(recipe: Recipe | null, e: MouseEvent) {
  if (scopeUncertain.value) return
  session++
  origin.value = e.currentTarget as HTMLButtonElement
  edit.value = recipe
}
async function close(changed: boolean, id?: string) {
  const closing = session
  edit.value = undefined
  if (scopeUncertain.value) return
  if (changed) await refresh(false)
  await nextTick()
  if (
    scopeUncertain.value ||
    closing !== session ||
    !create.value ||
    edit.value !== undefined
  )
    return
  const card = [
    ...document.querySelectorAll<HTMLButtonElement>('.recipe-card'),
  ].find((el) => el.dataset.id === id)
  const fallback = origin.value?.isConnected ? origin.value : create.value
  ;(card || fallback)?.focus()
}
</script>
<template>
  <section class="desk">
    <div class="line">
      <h1>组合配方</h1>
      <small v-if="data">{{ data.length }} 组</small>
      <button
        ref="create"
        class="primary push"
        :disabled="scopeUncertain || (loading && !data)"
        @click="open(null, $event)"
      >
        <Plus />
        新建配方
      </button>
    </div>
    <p v-if="loading && !data">正在读取配方</p>
    <p v-else-if="error && !data" role="alert">
      {{ error }}
      <button @click="refresh()">重试</button>
    </p>
    <div v-else-if="data && !cards.length" class="empty">
      <Layers />
      <h2>组合多枚 LoRA，调好权重后复制提示词</h2>
      <span class="muted">支持 WebUI 标签与 ComfyUI 清单</span>
    </div>
    <div v-else-if="data" class="recipe-grid">
      <button
        v-for="{ recipe, summary, risk } in cards"
        :key="recipe.id"
        :data-id="recipe.id"
        class="recipe-card"
        aria-haspopup="dialog"
        :aria-expanded="edit?.id === recipe.id"
        @click="open(recipe, $event)"
      >
        <span class="recipe-cover">
          <img
            v-if="recipe.preview_path"
            :src="preview(recipe.preview_path, library, recipe.revision)"
            alt=""
            loading="lazy"
          />
          <Layers v-else />
        </span>
        <div class="line">
          <strong>{{ recipe.name || '未命名配方' }}</strong>
          <small class="push">{{ recipe.loras.length }} 枚</small>
        </div>
        <small v-if="/核对/.test(risk)" class="risk">{{ risk }}</small>
        <small>{{ summary }}</small>
        <small v-if="!/核对/.test(risk)">{{ risk }}</small>
      </button>
    </div>
    <Transition :css="false" @leave="retire">
      <RecipeDrawer v-if="edit !== undefined" :recipe="edit" @close="close" />
    </Transition>
  </section>
</template>
