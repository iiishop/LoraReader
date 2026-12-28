<script setup lang="ts">
import { onBeforeUnmount, ref } from 'vue'
import { valid } from '../stores/recipe'
const value = defineModel<string>({ required: true })
defineProps<{ name: string }>()
const range = ref<HTMLInputElement>()
let drag: { pointerId: number; previous: string; cancelled: boolean } | undefined

function finishDrag() {
  if (!drag) return
  drag = undefined
  window.removeEventListener('keydown', onKeydown, true)
  window.removeEventListener('pointerup', onPointerUp, true)
  window.removeEventListener('pointercancel', onPointerCancel, true)
  window.removeEventListener('blur', onWindowBlur)
}
onBeforeUnmount(finishDrag)

function start(e: PointerEvent) {
  if (!e.isPrimary || e.button !== 0) return
  finishDrag()
  range.value!.setPointerCapture(e.pointerId)
  drag = { pointerId: e.pointerId, previous: value.value, cancelled: false }
  // Tab can move focus away while the native range keeps emitting input.
  window.addEventListener('keydown', onKeydown, true)
  window.addEventListener('pointerup', onPointerUp, true)
  window.addEventListener('pointercancel', onPointerCancel, true)
  window.addEventListener('blur', onWindowBlur)
}
function restore() {
  if (!drag) return
  drag.cancelled = true
  value.value = drag.previous
  if (range.value)
    range.value.value = valid(drag.previous) ? drag.previous : '0.8'
}
function onKeydown(e: KeyboardEvent) {
  if (!drag || e.key !== 'Escape') return
  e.preventDefault()
  e.stopPropagation()
  restore()
}
function onPointerUp(e: PointerEvent) {
  if (drag && (e.pointerId === drag.pointerId || e.pointerId === 0))
    finishDrag()
}
function onPointerCancel(e: PointerEvent) {
  if (!drag || (e.pointerId > 0 && e.pointerId !== drag.pointerId)) return
  e.preventDefault()
  e.stopPropagation()
  restore()
  finishDrag()
}
function onWindowBlur(e: FocusEvent) {
  if (e.target !== window) return
  restore()
  finishDrag()
}
function slide(e: Event) {
  const input = e.target as HTMLInputElement
  if (drag?.cancelled) input.value = valid(value.value) ? value.value : '0.8'
  else value.value = Number(input.value).toFixed(2)
}
function adjust(delta: number) {
  value.value = (
    Math.max(
      2,
      Math.min(
        30,
        (valid(value.value) ? Math.round(Number(value.value) * 20) : 16) +
          delta,
      ),
    ) / 20
  ).toFixed(2)
}
function key(e: KeyboardEvent) {
  if (e.isComposing) return
  const offsets: Record<string, number> = {
    ArrowUp: 1,
    ArrowDown: -1,
    Home: -30,
    End: 30,
  }
  if (Object.hasOwn(offsets, e.key)) {
    e.preventDefault()
    adjust(offsets[e.key])
  }
}
function wheel(e: WheelEvent) {
  if (drag || e.target !== document.activeElement || !e.deltaY) return
  e.preventDefault()
  adjust(-Math.sign(e.deltaY))
}
</script>
<template>
  <div class="weight line">
    <input
      ref="range"
      type="range"
      :style="{
        '--progress': valid(value)
          ? ((Number(value) - 0.1) / 1.4) * 100 + '%'
          : '50%',
      }"
      min="0.1"
      max="1.5"
      step="0.05"
      :aria-label="name + ' 权重'"
      :aria-valuetext="valid(value) ? value : '待调整'"
      :value="valid(value) ? value : 0.8"
      @pointerdown="start"
      @wheel="wheel"
      @pointercancel="onPointerCancel"
      @lostpointercapture="finishDrag"
      @input="slide"
    />
    <input
      inputmode="decimal"
      :aria-label="name + ' 精调'"
      v-model="value"
      :aria-invalid="!valid(value)"
      @keydown="key"
      @wheel="wheel"
      @blur="valid(value) && (value = Number(value).toFixed(2))"
    />
  </div>
  <small class="danger" v-if="!valid(value)">请输入 0.10–1.50，步进 0.05</small>
</template>
