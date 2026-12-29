<script setup lang="ts">
import { ref, watch, watchEffect } from 'vue'

const props = defineProps<{
  notice: {
    text: string
    action?: string
    run?: () => void
    error?: boolean
    pending?: boolean
  }
}>()
const emit = defineEmits<{ dismiss: [] }>()
const over = ref(false),
  focused = ref(false)
watch(
  () => props.notice,
  (_, __, cleanup) => {
    if (props.notice.pending || props.notice.error) return
    let remaining = 6000,
      start = 0,
      timer = 0
    function sync() {
      if (timer) remaining -= performance.now() - start
      clearTimeout(timer)
      timer = 0
      if (document.hidden || over.value || focused.value) return
      start = performance.now()
      timer = window.setTimeout(() => emit('dismiss'), remaining)
    }
    document.addEventListener('visibilitychange', sync)
    // Track hover/focus without resetting the elapsed time on each pause.
    const stop = watchEffect(sync)
    cleanup(() => {
      stop()
      clearTimeout(timer)
      document.removeEventListener('visibilitychange', sync)
    })
  },
  { immediate: true },
)
</script>
<template>
  <div
    class="transfer-receipt"
    :role="notice.error ? 'alert' : 'status'"
    @mouseenter="over = true"
    @mouseleave="over = false"
    @focusin="focused = true"
    @focusout="focused = false"
  >
    <span>{{ notice.text }}</span>
    <button v-if="notice.run" @click="notice.run">{{ notice.action }}</button>
    <button
      v-if="!notice.pending"
      aria-label="关闭提示"
      @click="emit('dismiss')"
    >
      ×
    </button>
  </div>
</template>
