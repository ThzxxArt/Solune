<script setup lang="ts">
import { computed } from 'vue'
import { NConfigProvider, NDialogProvider, NMessageProvider, zhCN, dateZhCN } from 'naive-ui'
import * as naiveUi from 'naive-ui'
import { locale } from './lib/i18n'
import { darkTheme, themeOverrides } from './ui'

const naiveLocale = computed(() => {
  if (locale.value !== 'en') return zhCN
  return Object.prototype.hasOwnProperty.call(naiveUi, 'enUS') ? (naiveUi as any).enUS : zhCN
})
const dateLocale = computed(() => {
  if (locale.value !== 'en') return dateZhCN
  return Object.prototype.hasOwnProperty.call(naiveUi, 'dateEnUS') ? (naiveUi as any).dateEnUS : dateZhCN
})
</script>

<template>
  <n-config-provider :theme="darkTheme" :theme-overrides="themeOverrides" :locale="naiveLocale" :date-locale="dateLocale">
    <n-message-provider>
      <n-dialog-provider>
        <router-view />
      </n-dialog-provider>
    </n-message-provider>
  </n-config-provider>
</template>
