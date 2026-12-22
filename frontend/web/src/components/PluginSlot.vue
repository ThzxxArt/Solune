<script setup lang="ts">
import { computed } from 'vue'
import { pluginUi } from '@/lib/plugins'

const props = defineProps<{ name: string }>()
const entries = computed(() => pluginUi.slots[props.name] || [])
</script>

<template>
  <template v-for="entry in entries" :key="entry.id">
    <component :is="entry.component" />
  </template>
</template>
