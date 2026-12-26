<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue'
import { X, CheckCircle2 } from 'lucide-vue-next'
import { motion } from '../composables/motion'
const emit = defineEmits<{ dismiss: [] }>()
const root = ref<HTMLElement>()
let timer: number,
  start = 0,
  drag = false
function pause() {
  clearTimeout(timer)
}
function resume() {
  pause()
  if (!document.hidden && !drag && !root.value?.matches(':hover,:focus-within'))
    timer = window.setTimeout(() => emit('dismiss'), 4000)
}
function down(e: PointerEvent) {
  if (!e.isPrimary) return
  pause()
  drag = true
  start = e.clientX
  root.value?.setPointerCapture(e.pointerId)
}
function up(e: PointerEvent) {
  if (!drag) return
  drag = false
  const el = root.value!,
    x = e.clientX - start
  el.style.transform = ''
  if (e.type === 'pointerup' && Math.abs(x) > el.clientWidth * 0.35)
    emit('dismiss')
  else {
    motion(el, { x }, 0.15)
    resume()
  }
}
onMounted(() => {
  motion(root.value!, { y: 8, opacity: 0 }, 0.2)
  resume()
  document.addEventListener('visibilitychange', resume)
})
onBeforeUnmount(() => {
  pause()
  document.removeEventListener('visibilitychange', resume)
})
</script>
<template>
  <div
    class="toast row"
    ref="root"
    @pointerdown="down"
    @pointermove="
      (e) => {
        if (drag)
          root!.style.transform = 'translateX(' + (e.clientX - start) + 'px)'
      }
    "
    @pointerup="up"
    @pointercancel="up"
    @mouseenter="pause"
    @mouseleave="resume"
    @focusin="pause"
    @focusout="resume"
  >
    <CheckCircle2 />
    <slot />
    <button aria-label="关闭提示" @pointerdown.stop @click="emit('dismiss')">
      <X />
    </button>
  </div>
</template>
