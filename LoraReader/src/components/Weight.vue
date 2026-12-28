<script setup lang="ts">
import { valid } from '../stores/recipe'
const value = defineModel<string>({ required: true })
defineProps<{ name: string }>()
let drag: { previous: string; cancelled: boolean } | undefined
function start(e: PointerEvent) {
  if (!e.isPrimary || e.button !== 0) return
  ;(e.currentTarget as HTMLElement).setPointerCapture(e.pointerId)
  drag = { previous: value.value, cancelled: false }
}
function cancel(e: Event) {
  if (!drag) return
  e.preventDefault()
  e.stopPropagation()
  // The native range may keep emitting input until the pointer is released.
  drag.cancelled = true
  value.value = drag.previous
  if (e.type === 'pointercancel') drag = undefined
  const input = e.currentTarget as HTMLInputElement
  input.value = valid(value.value) ? value.value : '0.8'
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
      @pointercancel="cancel"
      @pointerup="drag = undefined"
      @lostpointercapture="drag = undefined"
      @keydown.esc="cancel"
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
