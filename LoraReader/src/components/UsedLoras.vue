<script setup lang="ts">
import { computed, ref } from 'vue'
import type { Asset, UsedLora } from '../api'
import { assets } from '../stores/library'
import { findLoras, webuiTag } from '../utils/usedLoras'
import Badge from './Badge.vue'
import Copy from './Copy.vue'

const props = defineProps<{ items: UsedLora[] }>()
const emit = defineEmits<{ lookup: [target: Asset | string] }>()
const selected = ref<number>()
const matches = computed(() =>
  selected.value === undefined
    ? []
    : findLoras(assets.value, props.items[selected.value].name),
)
function lookup(index: number) {
  selected.value = selected.value === index ? undefined : index
  if (matches.value.length === 1) emit('lookup', matches.value[0])
}
</script>

<template>
  <section aria-label="已用 LoRA" class="used">
    <div class="row wrap">
      <strong>已用 LoRA · {{ items.length }}</strong>
      <Copy label="复制全部标签" :value="items.map(webuiTag).join(' ')" />
    </div>
    <div v-for="(item, i) in items" :key="i">
      <div class="row">
        <button
          class="lookup"
          :class="{ on: selected === i }"
          :aria-expanded="selected === i"
          title="在当前库查找"
          @click="lookup(i)"
        >
          <strong>{{ item.name }}</strong>
          <small
            >{{
              item.weight == null
                ? '权重未知 · 复制用 1'
                : '权重 ' + item.weight
            }}<template v-if="item.clip_weight != null">
              · CLIP {{ item.clip_weight }}</template
            ><template v-if="item.hash"> · {{ item.hash }}</template></small
          >
        </button>
        <Copy compact label="复制标签" :value="webuiTag(item)" />
      </div>
      <Transition
        name="reveal"
        @before-leave="(el) => ((el as HTMLElement).inert = true)"
        ><div
          v-if="selected === i && matches.length !== 1"
          class="choices"
          aria-live="polite"
        >
          <template v-if="matches.length">
            <small>请选择模型 · {{ matches.length }} 项</small>
            <button
              class="row"
              v-for="asset in matches"
              :key="asset.rel_path"
              @click="emit('lookup', asset)"
            >
              <span>{{ asset.rel_path }}</span>
              <Badge :name="asset.metadata.base_model" />
            </button>
          </template>
          <div v-else class="row wrap">
            当前库未找到
            <button @click="emit('lookup', item.name)">填入画廊搜索</button>
          </div>
        </div></Transition
      >
    </div>
  </section>
</template>

<style scoped>
.used,
.choices {
  display: grid;
  gap: 8px;
}
.used {
  padding-bottom: 16px;
  border-bottom: 1px solid var(--line);
}
.used .row {
  justify-content: space-between;
}
.lookup,
.choices button {
  text-align: left;
}
.lookup {
  display: block;
  flex: 1;
}
.lookup small {
  display: block;
}
.lookup.on small {
  color: inherit;
}
.choices {
  margin: 8px 0;
  padding-left: 10px;
  border-left: 2px solid var(--accent);
}
.choices .badge,
.used :deep(.copy) {
  flex: none;
}
</style>
