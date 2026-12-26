<script lang="ts">
// Only the most recent clipboard action may show success or suppress a double click.
let activeReset: (() => void) | undefined
</script>
<script setup lang="ts">
import { ref, watch, onBeforeUnmount, nextTick } from 'vue'
import { Copy, Check, Loader } from 'lucide-vue-next'
import Layer from './Layer.vue'
defineOptions({ inheritAttrs: false })
const props = defineProps<{
  value: string
  label?: string
  compact?: boolean
}>()
const state = ref(''),
  fallback = ref<HTMLTextAreaElement>()
let lastWrite = 0,
  timer: number,
  turn = 0
function reset() {
  if (activeReset === reset) activeReset = undefined
  turn++
  clearTimeout(timer)
  state.value = ''
}
watch(() => props.value, reset, { flush: 'sync' })
onBeforeUnmount(reset)
async function copy() {
  if (state.value === 'pending') return
  if (state.value === 'ok' && performance.now() - lastWrite < 300) {
    clearTimeout(timer)
    timer = window.setTimeout(reset, 1500)
    return
  }
  activeReset?.()
  activeReset = reset
  const id = ++turn
  state.value = 'pending'
  try {
    await navigator.clipboard.writeText(props.value)
    if (id !== turn) return
    lastWrite = performance.now()
    state.value = 'ok'
    timer = window.setTimeout(reset, 1500)
  } catch {
    if (id !== turn) return
    state.value = 'error'
    await nextTick()
    fallback.value?.select()
  }
}
</script>
<template>
  <button
    v-bind="$attrs"
    type="button"
    class="copy"
    :title="(label || '复制') + ' ' + value"
    :aria-label="(label || '复制') + ' ' + value"
    @click.stop="copy"
  >
    <Check v-if="state === 'ok'" />
    <Loader v-else-if="state === 'pending'" />
    <Copy v-else />
    <span v-if="!compact">{{ label || '复制' }}</span>
    <small v-if="state === 'ok'" role="status">已复制</small>
  </button>
  <Teleport to="body">
    <Layer v-if="state === 'error'" label="手动复制" @close="reset">
      <h2>未能写入剪贴板</h2>
      <textarea readonly ref="fallback" :value="value" />
      <button @click="reset">关闭</button>
    </Layer>
  </Teleport>
</template>
