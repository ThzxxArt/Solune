<script setup lang="ts">
import { CircleAlert, CircleCheck, Info } from 'lucide-vue-next'
import { useUiStore } from '@/stores/ui'

const ui = useUiStore()
</script>

<template>
  <Teleport to="body">
    <div class="toast-host" aria-live="polite">
      <transition-group name="toast">
        <div v-for="item in ui.toasts" :key="item.id" class="toast" :class="`toast--${item.tone}`" @click="ui.dismiss(item.id)">
          <CircleCheck v-if="item.tone === 'success'" :size="16" />
          <CircleAlert v-else-if="item.tone === 'error'" :size="16" />
          <Info v-else :size="16" />
          <span>{{ item.message }}</span>
          <button
            v-if="item.action"
            class="toast__action"
            type="button"
            @click.stop="ui.runAction(item.id)"
          >
            {{ item.action.label }}
          </button>
        </div>
      </transition-group>
    </div>
  </Teleport>
</template>

<style scoped>
.toast-host {
  position: fixed;
  top: max(20px, env(safe-area-inset-top));
  left: 50%;
  transform: translateX(-50%);
  z-index: 200;
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 10px;
  pointer-events: none;
}
.toast {
  display: inline-flex;
  align-items: center;
  gap: 8px;
  max-width: min(88vw, 520px);
  padding: 11px 18px;
  border-radius: 999px;
  font-size: 13.5px;
  font-weight: 500;
  color: var(--sol-text);
  background: rgba(16, 19, 34, 0.92);
  border: 1px solid var(--sol-border-strong);
  box-shadow: 0 18px 44px -16px rgba(0, 0, 0, 0.85);
  backdrop-filter: blur(18px);
  pointer-events: auto;
  cursor: pointer;
}
.toast--success svg {
  color: var(--sol-success);
}
.toast--error svg {
  color: var(--sol-danger);
}
.toast--info svg {
  color: var(--sol-gold);
}
.toast__action {
  flex: none;
  margin-left: 2px;
  padding: 4px 10px;
  border: 0;
  border-radius: 999px;
  background: rgba(246, 182, 75, 0.16);
  color: var(--sol-gold);
  font: inherit;
  font-weight: 700;
  cursor: pointer;
}
.toast__action:hover {
  background: rgba(246, 182, 75, 0.28);
}
.toast__action:focus-visible {
  outline: 2px solid var(--sol-gold);
  outline-offset: 2px;
}
.toast-enter-active,
.toast-leave-active {
  transition:
    opacity 0.3s var(--sol-ease),
    transform 0.35s var(--sol-ease-spring);
}
.toast-enter-from,
.toast-leave-to {
  opacity: 0;
  transform: translateY(-14px) scale(0.95);
}
</style>
