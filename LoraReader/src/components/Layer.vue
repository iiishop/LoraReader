<script lang="ts">
// Keep browser Back in sync with the native modal stack, including two
// dialogs dismissed in the same Vue update (e.g. Move and its parent).
const layers: string[] = []
let unwinding = false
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
import { motion } from '../composables/motion'
const props = defineProps<{ label: string; kind?: string }>()
const emit = defineEmits<{ close: [] }>()
const root = ref<HTMLDialogElement>()
let tween: ReturnType<typeof motion>
const token = crypto.randomUUID()
async function back() {
  if (unwinding || layers.at(-1) !== token || history.state?.layer === token)
    return
  emit('close')
  await nextTick()
  if (root.value?.open && layers.at(-1) === token)
    history.pushState({ layer: token }, '')
}
onMounted(() => {
  const el = root.value!
  el.showModal()
  layers.push(token)
  history.pushState({ layer: token }, '')
  window.addEventListener('popstate', back)
  if (props.kind === 'drawer') tween = motion(el, { x: 24, opacity: 0 }, 0.24)
  else if (props.kind !== 'viewer')
    tween = motion(el, { scale: 0.97, opacity: 0 }, 0.18)
})
onBeforeUnmount(() => {
  layers.splice(layers.indexOf(token), 1)
  window.removeEventListener('popstate', back)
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
    @click.self="
      (e) => {
        if (e.clientX < (e.target as HTMLElement).getBoundingClientRect().left)
          emit('close')
      }
    "
  >
    <slot />
  </dialog>
</template>
