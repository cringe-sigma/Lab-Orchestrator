import { defineConfig, loadEnv } from 'vite'
import vue from '@vitejs/plugin-vue'

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, process.cwd(), '')
  const backendHttp = env.VITE_BACKEND_URL || 'http://127.0.0.1:8088'
  const backendWs = backendHttp.replace(/^http/, 'ws')

  return {
    plugins: [vue()],
    server: {
      host: '0.0.0.0',
      port: 5173,
      proxy: {
        '/api': {
          target: backendHttp,
          changeOrigin: true,
        },
        '/ws': {
          target: backendWs,
          ws: true,
          changeOrigin: true,
        },
        '/static': {
          target: backendHttp,
          changeOrigin: true,
        },
      },
    },
    build: {
      // 保留历史哈希 chunk，避免热更新构建期间已打开的浏览器标签页异步加载旧 chunk 报 404 白屏
      emptyOutDir: false,
      chunkSizeWarningLimit: 550,
      rollupOptions: {
        output: {
          manualChunks(id) {
            const norm = id.replace(/\\/g, '/')
            if (norm.includes('node_modules')) {
              if (norm.includes('xterm')) return 'vendor-xterm'
              if (norm.includes('vue') || norm.includes('pinia') || norm.includes('axios')) {
                return 'vendor-core'
              }
              return 'vendor-misc'
            }
            if (
              norm.includes('/data/manualModulesData') ||
              norm.includes('/data/manualExperimentData')
            ) {
              return 'manual-data'
            }
          },
        },
      },
    },
  }
})
