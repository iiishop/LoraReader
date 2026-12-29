<script setup lang="ts">
defineProps<{ name: string; plain?: boolean }>()
</script>
<template>
  <span class="badge" :class="{ plain }">{{ name }}</span>
</template>
