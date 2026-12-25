import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'
import { viteSingleFile } from 'vite-plugin-singlefile'
import type { Plugin } from 'vite'

// index.html ships connect-src 'none': the page never fetches anything, and the
// pywebview bridge (WebView2 postMessage) is not subject to connect-src. Only the dev
// server needs a connection, for hot reload over a WebSocket.
function devServerConnect(): Plugin {
  return {
    name: 'flit-dev-csp',
    apply: 'serve',
    transformIndexHtml(html) {
      return html.replace("connect-src 'none'", "connect-src 'self' ws:")
    },
  }
}

export default defineConfig({
  plugins: [vue(), viteSingleFile(), devServerConnect()],
  build: {
    outDir: '../ui',
    emptyOutDir: true,
    assetsInlineLimit: 100000000,
    cssCodeSplit: false,
  },
  // consistency.test.ts reads the stylesheets; vitest hands them over empty otherwise.
  test: { css: true },
})
