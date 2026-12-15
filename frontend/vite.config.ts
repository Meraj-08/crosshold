import { readFile } from 'node:fs'
import { homedir } from 'node:os'
import { join } from 'node:path'
import react from '@vitejs/plugin-react'
import { defineConfig } from 'vite'

// The API runs separately (make serve, http://127.0.0.1:8000). /api/* is proxied to it in development,
// so the page and the API share an origin. CROSSHOLD_API overrides the target.
export default defineConfig({
  plugins: [react(), {
    name: 'local-live-endpoint',
    configureServer(server) {
      if (server.config.env.VITE_DEMO_STATIC !== '1') return
      server.middlewares.use('/live-endpoint.json', (_request, response, next) => {
        readFile(join(homedir(), 'crosshold-live', 'live-endpoint.json'), (error, data) => {
          if (error) return next()
          response.setHeader('Content-Type', 'application/json')
          response.setHeader('Cache-Control', 'no-store')
          response.end(data)
        })
      })
    },
  }],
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
