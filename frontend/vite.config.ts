import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The API runs separately (make serve, http://127.0.0.1:8000). /api/* is proxied to it in development,
// so the page and the API share an origin. CROSSHOLD_API overrides the target.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: process.env.CROSSHOLD_API ?? 'http://127.0.0.1:8000',
        changeOrigin: true,
        rewrite: (path) => path.replace(/^\/api/, ''),
      },
    },
  },
})
