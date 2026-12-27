import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

const api = process.env.DESK_API ?? 'http://127.0.0.1:8080'

export default defineConfig({
  plugins: [react()],
  build: { sourcemap: false, assetsInlineLimit: 0 },
  server: { host: '127.0.0.1', port: 5173, proxy: { '/api': { target: api, changeOrigin: false } } },
})
