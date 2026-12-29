<script lang="ts">
// Keep browser Back in sync with the native modal stack, including two
// dialogs dismissed in the same Vue update (e.g. Move and its parent).
const layers: string[] = []
let unwinding = false
let handlingBack: string | undefined
function rewind() {
  if (
    unwinding ||
    !history.state?.layer ||
    layers.includes(history.state.layer)
  )
    return
  unwinding = true
  window.addEventListener(
    'popstate',
    () => {
      unwinding = false
      rewind()
    },
    { once: true },
  )
  history.back()
}
</script>
<script setup lang="ts">
import { ref, onMounted, onBeforeUnmount, nextTick } from 'vue'
import { motion, mountDetail, type CardOrigin } from '../composables/motion'
const props = defineProps<{
  label: string
  kind?: string
  anchor?: CardOrigin | null
}>()
const emit = defineEmits<{ close: [] }>()
const root = ref<HTMLDialogElement>()
let tween: ReturnType<typeof motion>
let release: (() => void) | undefined
function outside(e: MouseEvent) {
  const r = root.value!.getBoundingClientRect()
  if (
    e.clientX < r.left ||
    (props.kind === 'model-detail' &&
      (e.clientX >= r.right || e.clientY < r.top || e.clientY >= r.bottom))
  )
    emit('close')
}
const token = crypto.randomUUID()
async function back() {
  if (unwinding || layers.at(-1) !== token || history.state?.layer === token)
    return
  handlingBack = token
  emit('close')
  await nextTick()
  handlingBack = undefined
  if (root.value?.open && layers.at(-1) === token)
    history.pushState({ layer: token }, '')
}
onMounted(() => {
  const el = root.value!
  el.showModal()
  // Back consumed the parent's entry. If it opens a confirmation instead
  // of closing, restore it before the child becomes the top history entry.
  if (handlingBack && layers.at(-1) === handlingBack)
    history.pushState({ layer: handlingBack }, '')
  layers.push(token)
  history.pushState({ layer: token }, '')
  window.addEventListener('popstate', back)
  if (props.kind === 'model-detail') release = mountDetail(el, props.anchor)
  else if (props.kind === 'drawer')
    tween = motion(el, { x: 24, opacity: 0 }, 0.24)
  else if (props.kind !== 'viewer')
    tween = motion(el, { scale: 0.97, opacity: 0 }, 0.18)
})
onBeforeUnmount(() => {
  layers.splice(layers.indexOf(token), 1)
  window.removeEventListener('popstate', back)
  release?.()
  tween?.kill()
  root.value?.close()
  rewind()
})
</script>
<template>
  <dialog
    :class="kind"
    :aria-label="label"
    ref="root"
    @keydown.esc="
      (e) => {
        if (e.isComposing) e.preventDefault()
      }
    "
    @cancel.prevent="emit('close')"
    @click.self="outside"
  >
    <div
      v-if="kind === 'model-detail'"
      class="detail-plate"
      aria-hidden="true"
    />
    <slot />
  </dialog>
</template>
