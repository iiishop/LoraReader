<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { Shirt, Check } from 'lucide-vue-next'
import { photo, type Picture, type Config } from '../api'
import { library } from '../stores/library'
import { mergePrompt, type Costume } from '../utils/costumes'
import Copy from './Copy.vue'
import '../styles/costumes.css'

const props = defineProps<{
  rows: Costume[]
  pictures: Picture[]
  trigger: Config['activation_text']
  locked: boolean
  ready: boolean
}>()
defineEmits<{ manage: [index: number] }>()
const manage = ref<HTMLButtonElement>()
defineExpose({ focusManage: () => manage.value?.focus() })
const selected = defineModel<number>('selected', { required: true })
const row = computed(() => props.rows[selected.value] ?? props.rows[0])
const index = ref(0)
const images = computed(() =>
  row.value?.previews.map((name) =>
    props.pictures.find((p) => p.filename === name),
  ),
)
const current = computed(() => images.value?.[index.value])
watch(row, (value) => (index.value = value?.main_preview_index ?? 0), {
  immediate: true,
})
</script>
<template>
  <button v-if="!ready" disabled>管理服装</button>
  <section v-else class="costumes" aria-label="服装">
    <div class="row wrap">
      <Shirt /><strong>服装 · {{ rows.length }}</strong>
      <button
        class="manage"
        ref="manage"
        :disabled="locked"
        @click="$emit('manage', rows.indexOf(row))"
      >
        {{ row ? '管理服装' : '添加服装' }}
      </button>
    </div>
    <template v-if="row">
      <div class="row wrap">
        <button
          v-for="(item, i) in rows"
          :key="i"
          :aria-pressed="item === row"
          @click="selected = i"
        >
          {{ i + 1 }} · {{ item.name || '未命名' }}
        </button>
      </div>
      <div class="outfit">
        <img
          v-if="current"
          :key="current.url"
          :src="photo(current.url, library)"
          alt="服装预览"
        />
        <small v-else>{{
          images.length ? '预览缺失 · 请在管理服装中解绑' : '未绑定预览'
        }}</small>
        <pre>{{ row.prompt || '暂无服装词' }}</pre>
      </div>
      <div v-if="images.length" class="strip">
        <button
          v-for="(p, i) in images"
          :key="i"
          :class="{ missing: !p }"
          :aria-pressed="index === i"
          :aria-label="'服装图 ' + (i + 1)"
          @click="index = i"
        >
          <img v-if="p" :src="photo(p.url, library)" alt="" loading="lazy" />
          <span v-else>缺图</span>
          <small v-if="i === row.main_preview_index">封面</small>
          <Check v-if="index === i" aria-hidden="true" />
        </button>
      </div>
      <div v-if="row.prompt.trim()" class="row wrap">
        <Copy label="复制服装词" :value="row.prompt" />
        <Copy label="复制完整词" :value="mergePrompt(trigger, row.prompt)" />
      </div>
    </template>
  </section>
</template>
