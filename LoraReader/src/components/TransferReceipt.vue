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
  // Keep the receipt in the modal's top layer but outside its scroll flow.
  function place() {
    const box = dialog.getBoundingClientRect()
    const below = innerHeight - box.bottom
    const above = box.top > below
    const gap = Math.max(box.top, below)
    bar.classList.toggle('detached', gap >= 80)
    if (gap < 80) {
      bar.removeAttribute('style')
      return
    }
    bar.style.left = box.left + 'px'
    bar.style.width = box.width + 'px'
    bar.style.maxHeight = gap - 24 + 'px'
    bar.style.top = above ? 'auto' : box.bottom + 8 + 'px'
    bar.style.bottom = above ? innerHeight - box.top + 8 + 'px' : 'auto'
  }
  place()
  const position = new MutationObserver(place)
  position.observe(dialog, { attributes: true, attributeFilter: ['style'] })
  window.addEventListener('resize', place)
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
    const limit = bar.classList.contains('detached')
      ? dialog.getBoundingClientRect().bottom
      : bar.getBoundingClientRect().top
    const overlap = bottom + 8 - limit
    if (overlap > 0) dialog.scrollTop += Math.ceil(overlap)
  }
  const observer = new ResizeObserver(() => {
    dialog.style.setProperty(
      '--receipt-height',
      bar.classList.contains('detached') ? '0px' : bar.offsetHeight + 'px',
    )
    reveal()
  })
  observer.observe(bar)
  dialog.addEventListener('focusin', reveal)
  detach = () => {
    position.disconnect()
    window.removeEventListener('resize', place)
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
