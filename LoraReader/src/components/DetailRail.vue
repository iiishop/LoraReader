<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref } from 'vue'

defineProps<{ controls: string }>()
const plane = ref<HTMLElement>()
const rail = ref<HTMLElement>()
const thumb = ref<HTMLElement>()
let dialog: HTMLDialogElement
let observer: ResizeObserver
let drag: { id: number; grab: number } | undefined

// The dialog remains the sole scroll container. Write directly so scroll
// events and ResizeObserver both paint the current position before layout ends.
function sync() {
  const track = rail.value!
  const page = dialog.clientHeight
  const max = dialog.scrollHeight - page
  track.hidden = max <= 0
  if (track.hidden) return
  const length = track.clientHeight
  const size = Math.min(
    length,
    Math.max(32, (length * page) / dialog.scrollHeight),
  )
  const top = ((length - size) * dialog.scrollTop) / max
  thumb.value!.style.height = size + 'px'
  thumb.value!.style.transform = `translateY(${top}px)`
  track.setAttribute('aria-valuemax', String(max))
  track.setAttribute('aria-valuenow', String(Math.round(dialog.scrollTop)))
}

// Invert the plate's rotation and scale about the transformed track center.
function localY(e: PointerEvent) {
  const track = rail.value!
  const r = track.getBoundingClientRect()
  const style = getComputedStyle(plane.value!)
  const angle = (parseFloat(style.rotate) * Math.PI) / 180
  const scale = new DOMMatrix(
    style.transform === 'none' ? undefined : style.transform,
  ).d
  const dx = e.clientX - r.left - r.width / 2
  const dy = e.clientY - r.top - r.height / 2
  return (
    track.clientHeight / 2 +
    (dx * Math.sin(angle) + dy * Math.cos(angle)) / scale
  )
}
function down(e: PointerEvent) {
  if (e.button || !e.isPrimary || drag) return
  e.preventDefault()
  const track = rail.value!
  track.focus({ preventScroll: true })
  const y = localY(e)
  const start = new DOMMatrix(thumb.value!.style.transform).f
  const grab = y - start
  if (grab < 0 || grab > parseFloat(thumb.value!.style.height)) {
    dialog.scrollTop += Math.sign(grab) * dialog.clientHeight
    sync()
    return
  }
  track.setPointerCapture(e.pointerId)
  drag = { id: e.pointerId, grab }
  track.classList.add('dragging')
}
function move(e: PointerEvent) {
  if (drag?.id !== e.pointerId) return
  const travel =
    rail.value!.clientHeight - parseFloat(thumb.value!.style.height)
  if (travel <= 0) return
  dialog.scrollTop =
    ((localY(e) - drag.grab) / travel) *
    (dialog.scrollHeight - dialog.clientHeight)
  sync()
}
function release(e: PointerEvent) {
  if (drag?.id !== e.pointerId) return
  drag = undefined
  rail.value!.classList.remove('dragging')
}
function key(e: KeyboardEvent) {
  const page = dialog.clientHeight
  const jumps: Record<string, number> = {
    ArrowUp: -40,
    ArrowDown: 40,
    PageUp: -page,
    PageDown: page,
    Home: -dialog.scrollHeight,
    End: dialog.scrollHeight,
  }
  if (!Object.hasOwn(jumps, e.key) || e.isComposing) return
  e.preventDefault()
  dialog.scrollTop += jumps[e.key]
  sync()
}
onMounted(() => {
  dialog = plane.value!.closest('dialog')!
  dialog.addEventListener('scroll', sync)
  observer = new ResizeObserver(sync)
  observer.observe(dialog)
  observer.observe(rail.value!)
  observer.observe(dialog.querySelector('.detail-content')!)
})
onBeforeUnmount(() => {
  observer.disconnect()
  dialog.removeEventListener('scroll', sync)
})
</script>
<template>
  <div ref="plane" class="detail-rail-plane">
    <div
      ref="rail"
      class="detail-rail"
      hidden
      role="scrollbar"
      tabindex="0"
      aria-label="详情滚动条"
      aria-orientation="vertical"
      aria-valuemin="0"
      :aria-controls="controls"
      @keydown="key"
      @pointerdown="down"
      @pointermove="move"
      @lostpointercapture="release"
      @pointercancel="release"
    >
      <span ref="thumb" />
    </div>
  </div>
</template>
