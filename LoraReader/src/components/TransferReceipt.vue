<script setup lang="ts">
import { ref, watch, watchEffect, onMounted, onBeforeUnmount } from 'vue'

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
const root = ref<HTMLElement>()
let detach: (() => void) | undefined
onMounted(() => {
  const bar = root.value!
  const dialog = bar.closest('dialog')!
  // Chromium can consider a partially covered button already in view.
  // Account for the sticky bar even when native focus scrolling did nothing.
  function reveal() {
    const el = document.activeElement
    if (
      !(el instanceof HTMLElement) ||
      el.closest('dialog') !== dialog ||
      bar.contains(el) ||
      el.closest('.costume-fan:not(.inline)') ||
      !el.matches(':focus-visible')
    )
      return
    const bottom = el.getBoundingClientRect().bottom
    const overlap = bottom + 8 - bar.getBoundingClientRect().top
    if (overlap > 0) dialog.scrollTop += Math.ceil(overlap)
  }
  const observer = new ResizeObserver(() => {
    dialog.style.setProperty('--receipt-height', bar.offsetHeight + 'px')
    reveal()
  })
  observer.observe(bar)
  dialog.addEventListener('focusin', reveal)
  detach = () => {
    observer.disconnect()
    dialog.removeEventListener('focusin', reveal)
    dialog.style.removeProperty('--receipt-height')
  }
})
onBeforeUnmount(() => detach?.())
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
    ref="root"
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
