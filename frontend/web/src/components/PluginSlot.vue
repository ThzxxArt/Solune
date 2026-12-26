<script setup lang="ts">
import { computed, defineComponent, h, onErrorCaptured, ref, toRaw, watch, type Component, type PropType } from 'vue'
import { t } from '@/lib/i18n'
import { pluginUi } from '@/lib/plugins'

const props = defineProps<{ name: string }>()
const entries = computed(() => pluginUi.slots[props.name] || [])
// Stable primitive identity per raw component object; hot-reload replacements get a new key
// without passing reactive component objects through props.
const componentIds = new WeakMap<object, number>()
let nextComponentId = 0
function componentKey(component: Component): number {
  const raw = toRaw(component) as unknown as object
  let id = componentIds.get(raw)
  if (id === undefined) {
    id = ++nextComponentId
    componentIds.set(raw, id)
  }
  return id
}

const SlotBoundary = defineComponent({
  name: 'PluginSlotBoundary',
  props: {
    pluginId: { type: String as PropType<string>, default: '' },
    // Identity of the component rendered in the slot; a hot-reloaded plugin replacement resets the boundary.
    resetKey: { type: Number, default: 0 },
  },
  setup(boundaryProps, { slots }) {
    const failed = ref(false)
    onErrorCaptured((error) => {
      failed.value = true
      console.warn(`[solune] UI plugin ${boundaryProps.pluginId} slot render failed`, error)
      return false
    })
    watch(
      () => [boundaryProps.pluginId, boundaryProps.resetKey],
      () => {
        failed.value = false
      },
    )
    return () =>
      failed.value
        ? h('div', { class: 'plugin-slot-error', role: 'status' }, t('插件内容暂不可用'))
        : slots.default?.()
  },
})
</script>

<template>
  <template v-for="entry in entries" :key="entry.id">
    <SlotBoundary :plugin-id="entry.pluginId" :reset-key="componentKey(entry.component)">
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
