import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'

const backend = process.env.SOLUNE_BACKEND || 'http://127.0.0.1:8000'

export default defineConfig(({ command }) => ({
  // Production builds use relative asset URLs so the backend can inject <base href> at runtime
  // for sub-path deployments (SOLUNE_BASE_PATH=/solune).
  base: command === 'build' ? './' : '/',
  plugins: [vue()],
  worker: {
    format: 'es',
  },
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
    host: true,
    proxy: {
      '/api': { target: backend, changeOrigin: true, ws: true },
      '/healthz': { target: backend, changeOrigin: true },
    },
  },
  build: {
    outDir: 'dist',
    chunkSizeWarningLimit: 1600,
    rollupOptions: {
      output: {
        manualChunks: {
          player: ['artplayer', 'hls.js'],
          vendor: ['vue', 'vue-router', 'pinia', '@tanstack/vue-query'],
        },
      },
    },
  },
}))
