<script setup lang="ts">
import { ref } from 'vue'
import Layer from '../components/Layer.vue'
import { preview } from '../stores/recipe'
import { library } from '../stores/library'
defineProps<{ pictures: string[]; version: string }>()
const emit = defineEmits<{ close: [] }>()
const selected = defineModel<string[]>({ required: true })
const linked = ref(true)
const initial = () => ({ scale: 1, x: 0, y: 0 })
const views = ref([initial(), initial()])
function sync(i: number) {
  if (linked.value) views.value[1 - i] = { ...views.value[i] }
}
function zoom(i: number, delta: number) {
  const v = views.value[i]
  v.scale = Math.min(12, Math.max(1, v.scale * delta))
  if (v.scale === 1) Object.assign(v, initial())
  sync(i)
}
function pan(i: number, e: PointerEvent) {
  const el = e.currentTarget as HTMLElement
  if (!el.hasPointerCapture(e.pointerId)) return
  const v = views.value[i]
  const img = el.querySelector('img')!
  const limit = (n: number) => Math.max(-0.5, Math.min(0.5, n))
  v.x = limit(v.x + e.movementX / (img.width * v.scale))
  v.y = limit(v.y + e.movementY / (img.height * v.scale))
  sync(i)
}
function wheel(i: number, e: WheelEvent) {
  if (e.ctrlKey || e.metaKey) return
  e.preventDefault()
  zoom(i, Math.exp(-e.deltaY * 0.0015))
}
</script>
<template>
  <Layer kind="viewer" label="效果图对比" @close="emit('close')">
    <div class="line compare-tools">
      <button @click="emit('close')">返回配方</button>
      <label>
        <input type="checkbox" v-model="linked" @change="sync(0)" />
        联动缩放
      </label>
      <button @click="views = [initial(), initial()]">复位</button>
    </div>
    <div class="compare">
      <section v-for="(v, i) in views" :key="i">
        <div class="line">
          <label>
            更换 {{ i ? 'B' : 'A' }}
            <select v-model="selected[i]">
              <option
                v-for="p in pictures"
                :key="p"
                :value="p"
                :disabled="p === selected[1 - i]"
              >
                {{ decodeURIComponent(p.split('/').at(-1)!) }}
              </option>
            </select>
          </label>
          <button @click="zoom(i, 0.8)">−</button>
          {{ Math.round(v.scale * 100) }}%
          <button @click="zoom(i, 1.25)">+</button>
        </div>
        <div
          class="pair"
          @pointerdown="
            ($event.currentTarget as HTMLElement).setPointerCapture(
              $event.pointerId,
            )
          "
          @pointermove="pan(i, $event)"
          @wheel="wheel(i, $event)"
        >
          <img
            :src="preview(selected[i], library, version)"
            :alt="i ? 'B' : 'A'"
            draggable="false"
            :style="{
              transform:
                'scale(' +
                v.scale +
                ') translate(' +
                v.x * 100 +
                '%,' +
                v.y * 100 +
                '%)',
            }"
          />
        </div>
      </section>
    </div>
  </Layer>
</template>
