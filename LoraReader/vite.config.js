import { fileURLToPath, URL } from 'node:url'

import { defineConfig } from 'vite'
import vue from '@vitejs/plugin-vue'
import vueDevTools from 'vite-plugin-vue-devtools'

// https://vite.dev/config/
export default defineConfig({
  plugins: [
    vue(),
    vueDevTools(),
  ],
  server: { proxy: { '^/(config|folders|lora-|scan-all-|preview|upload-preview|swap-preview|update-config|base-models|select-folder|move-lora|combination-|png-info|health)': 'http://127.0.0.1:5000' } },
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url))
    },
  },
})
