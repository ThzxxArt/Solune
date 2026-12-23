<script setup lang="ts">
import { onMounted } from 'vue'
import { useRoute } from 'vue-router'
import AppShell from '@/components/AppShell.vue'
import AuroraBg from '@/components/AuroraBg.vue'
import ToastHost from '@/components/ToastHost.vue'
import { loadUiPlugins } from '@/lib/plugins'
import { useAuthStore } from '@/stores/auth'

const route = useRoute()
const auth = useAuthStore()

onMounted(() => {
  if (auth.user) {
    // UI plugins only load for signed-in sessions; failures are non-fatal.
    void loadUiPlugins()
  }
})
</script>

<template>
  <AuroraBg />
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
