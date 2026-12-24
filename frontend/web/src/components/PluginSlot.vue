<script setup lang="ts">
import { computed, defineComponent, h, onErrorCaptured, ref, type PropType } from 'vue'
import { t } from '@/lib/i18n'
import { pluginUi } from '@/lib/plugins'

const props = defineProps<{ name: string }>()
const entries = computed(() => pluginUi.slots[props.name] || [])

const SlotBoundary = defineComponent({
  name: 'PluginSlotBoundary',
  props: {
    pluginId: { type: String as PropType<string>, default: '' },
  },
  setup(boundaryProps, { slots }) {
    const failed = ref(false)
    onErrorCaptured((error) => {
      failed.value = true
      console.warn(`[solune] UI plugin ${boundaryProps.pluginId} slot render failed`, error)
      return false
    })
    return () =>
      failed.value
        ? h('div', { class: 'plugin-slot-error', role: 'status' }, t('插件内容暂不可用'))
        : slots.default?.()
  },
})
</script>

<template>
  <template v-for="entry in entries" :key="entry.id">
    <SlotBoundary :plugin-id="entry.pluginId">
      <component :is="entry.component" />
    </SlotBoundary>
  </template>
</template>

<style scoped>
.plugin-slot-error {
  margin: 8px 0;
  padding: 10px 14px;
  border-radius: 12px;
  font-size: 12.5px;
  color: var(--sol-text-2, rgba(244, 245, 248, 0.64));
  background: rgba(255, 255, 255, 0.04);
  border: 1px dashed rgba(255, 255, 255, 0.12);
}
</style>
