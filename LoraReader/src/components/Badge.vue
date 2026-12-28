<script lang="ts">
import { families, familyOf } from '../stores/catalog'

const colors = [
  'FFC493482F21',
  'FFAF984B2F2B',
  'A5D8FF20384A',
  'B6BFFF2B3155',
  'FFAACE47283D',
  'D8B8FF392B4C',
  'EDACFF43274A',
  'BFD59B303C26',
  'F3D78541371E',
  '92E4DF1F3E40',
  'A7EAC4203C31',
  '97DDF7203C4C',
  'E5DDAC393923',
  'CBD1DA2E353E',
]
export function style(name: string) {
  const c = colors[families.indexOf(familyOf(name))] || colors.at(-1)!
  return { color: '#' + c.slice(0, 6), background: '#' + c.slice(6) }
}
</script>
<script setup lang="ts">
defineProps<{ name: string; plain?: boolean }>()
</script>
<template>
  <span
    class="badge"
    :class="{ plain }"
    :style="plain ? { color: style(name).color } : style(name)"
    >{{ name }}</span
  >
</template>
