import { QueryClient, VueQueryPlugin } from '@tanstack/vue-query'
import { createPinia } from 'pinia'
import { createApp } from 'vue'
import App from './App.vue'
import router from './router'
import { t } from './lib/i18n'
import { installNativeLinkHandling } from './lib/native'
import { watchServiceWorkerUpdates } from './lib/pwa'
import { initTvMode } from './lib/tv'
import { BASE_PATH, withBase } from './lib/runtime'
import { useUiStore } from './stores/ui'
import './style.css'

const queryClient = new QueryClient({
  defaultOptions: {
    queries: {
      staleTime: 30_000,
      retry: 1,
      refetchOnWindowFocus: false,
    },
  },
})

const pinia = createPinia()
const app = createApp(App)
app.use(pinia)
const ui = useUiStore(pinia)
ui.initTheme()
initTvMode()
installNativeLinkHandling()
app.use(router)
app.use(VueQueryPlugin, { queryClient })
app.mount('#app')

if ('serviceWorker' in navigator && import.meta.env.PROD) {
  window.addEventListener('load', () => {
    const hadController = !!navigator.serviceWorker.controller
    const registration = BASE_PATH
      ? navigator.serviceWorker.register(withBase('/sw.js'), { scope: `${BASE_PATH}/` })
      : navigator.serviceWorker.register('/sw.js')
    registration
      .then((reg) => {
        watchServiceWorkerUpdates(reg, hadController, () => {
          ui.toast(t('发现新版本，刷新页面即可更新'), 'info', 12000, {
            label: t('立即刷新'),
            onAction: () => window.location.reload(),
          })
        })
      })
      .catch(() => undefined)
  })
}
