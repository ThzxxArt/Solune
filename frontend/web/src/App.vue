<script setup lang="ts">
import { onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import AppShell from '@/components/AppShell.vue'
import AuroraBg from '@/components/AuroraBg.vue'
import ToastHost from '@/components/ToastHost.vue'
import { t } from '@/lib/i18n'
import { loadUiPlugins, resetPluginUi } from '@/lib/plugins'
import { useAuthStore } from '@/stores/auth'
import { usePlayerStore } from '@/stores/player'

const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const offline = ref(false)

function syncNetworkStatus() {
  offline.value = typeof navigator !== 'undefined' && navigator.onLine === false
}

function onUnauthorized() {
  auth.clearSession()
  void usePlayerStore().close()
  if (!route.meta.public) {
    void router.push({
      path: '/login',
      query: route.fullPath && route.fullPath !== '/' ? { redirect: route.fullPath } : undefined,
    })
  }
}

async function onOnline() {
  syncNetworkStatus()
  if (auth.user || route.name !== 'login') return
  await auth.bootstrap(true)
  if (!auth.user) return
  const raw = route.query.redirect
  const redirect = typeof raw === 'string' && raw.startsWith('/') && !raw.startsWith('//') ? raw : '/'
  void router.replace(redirect)
}

onMounted(() => {
  syncNetworkStatus()
  window.addEventListener('online', onOnline)
  window.addEventListener('offline', syncNetworkStatus)
  window.addEventListener('solune:unauthorized', onUnauthorized)
})

watch(
  () => auth.user,
  (user) => {
    if (user) {
      // UI plugins only load for signed-in sessions; failures are non-fatal.
      void loadUiPlugins()
    } else {
      resetPluginUi()
    }
  },
  { immediate: true },
)

onBeforeUnmount(() => {
  window.removeEventListener('online', onOnline)
  window.removeEventListener('offline', syncNetworkStatus)
  window.removeEventListener('solune:unauthorized', onUnauthorized)
})
</script>

<template>
  <AuroraBg />
  <div v-if="offline" class="offline-banner" role="status" aria-live="polite">
    {{ t('当前处于离线状态，请检查网络连接') }}
  </div>
  <router-view v-if="route.meta.bare" v-slot="{ Component }">
    <transition name="page" mode="out-in">
      <component :is="Component" />
    </transition>
  </router-view>
  <AppShell v-else>
    <router-view v-slot="{ Component, route: current }">
      <transition name="page" mode="out-in">
        <component :is="Component" :key="current.fullPath" />
      </transition>
    </router-view>
  </AppShell>
  <ToastHost />
</template>

<style scoped>
.offline-banner {
  position: fixed;
  top: max(12px, env(safe-area-inset-top));
  left: 50%;
  z-index: 2200;
  transform: translateX(-50%);
  max-width: calc(100vw - 32px);
  padding: 8px 16px;
  border-radius: 999px;
  border: 1px solid rgba(255, 190, 100, 0.35);
  background: rgba(34, 26, 14, 0.94);
  color: #ffd98f;
  font-size: 12.5px;
  line-height: 1.4;
  text-align: center;
  box-shadow: 0 16px 40px -18px rgba(0, 0, 0, 0.8);
  backdrop-filter: blur(12px);
  pointer-events: none;
}
</style>
