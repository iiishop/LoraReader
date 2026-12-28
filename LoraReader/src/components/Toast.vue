<script setup lang="ts">
import { onMounted, onBeforeUnmount, ref } from 'vue'
import { X, CheckCircle2 } from 'lucide-vue-next'
import { motion } from '../composables/motion'
const emit = defineEmits<{ dismiss: [] }>()
const root = ref<HTMLElement>()
let timer: number | undefined,
  started = 0,
  remaining = 4000,
  start = 0,
  pointer: number | undefined,
  tween: ReturnType<typeof motion>
function pause() {
  if (timer === undefined) return
  clearTimeout(timer)
  timer = undefined
  remaining -= performance.now() - started
}
function resume() {
  pause()
  if (
    root.value &&
    !document.hidden &&
    pointer === undefined &&
    !root.value?.matches(':hover,:focus-within')
  ) {
    started = performance.now()
    timer = window.setTimeout(() => emit('dismiss'), remaining)
  }
}
function down(e: PointerEvent) {
  if (!e.isPrimary || e.button !== 0 || pointer !== undefined) return
  pause()
  pointer = e.pointerId
  const transform = getComputedStyle(root.value!).transform
  start = e.clientX - (transform === 'none' ? 0 : new DOMMatrix(transform).m41)
  tween?.kill()
  root.value!.style.transform = 'translateX(' + (e.clientX - start) + 'px)'
  root.value?.setPointerCapture(e.pointerId)
}
function up(e: PointerEvent) {
  if (pointer !== e.pointerId) return
  pointer = undefined
  const el = root.value!,
    x =
      e.type === 'pointerup'
        ? e.clientX - start
        : new DOMMatrix(el.style.transform).m41
  if (e.type === 'pointerup' && Math.abs(x) > el.clientWidth * 0.35) {
    el.style.transform = 'translateX(' + x + 'px)'
    emit('dismiss')
  } else {
    el.style.transform = ''
    tween = motion(el, { x }, 0.15)
    resume()
  }
}
onMounted(() => {
  tween = motion(root.value!, { y: 8, opacity: 0 }, 0.2)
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
        if (pointer === e.pointerId)
          root!.style.transform = 'translateX(' + (e.clientX - start) + 'px)'
      }
    "
    @pointerup="up"
    @pointercancel="up"
    @lostpointercapture="up"
    @mouseenter="pause"
    @mouseleave="resume"
    @focusin="pause"
    @focusout="() => $nextTick(resume)"
  >
    <CheckCircle2 />
    <slot />
    <button aria-label="关闭提示" @pointerdown.stop @click="emit('dismiss')">
      <X />
    </button>
  </div>
</template>
