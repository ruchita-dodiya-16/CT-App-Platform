import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'
import path from 'path'
import { joinUrlPath, normalizeViteBasePath } from './src/lib/joinPath.js'

// Always normalize so "/app" cannot produce corrupted asset URLs (e.g. /appenv.js).
const basePath = normalizeViteBasePath(process.env.VITE_APP_BASE_PATH || '/')

/** Injects a safely joined runtime env.js path into index.html at build time. */
function runtimeEnvScriptPlugin() {
  const envScriptSrc = joinUrlPath(basePath, 'env.js')
  return {
    name: 'ct-runtime-env-script',
    transformIndexHtml(html) {
      return html.replace(
        /<script\s+src="__CT_RUNTIME_ENV_JS__"><\/script>/,
        `<script src="${envScriptSrc}"></script>`,
      )
    },
  }
}

export default defineConfig({
  base: basePath,
  plugins: [react(), runtimeEnvScriptPlugin()],
  resolve: {
    alias: { '@': path.resolve(__dirname, './src') },
  },
  server: {
    host: true,
    port: 8080,
    allowedHosts: [
      'app.cognitivtrust.com',
      'dev-app.cognitivtrust.com',
      'localhost',
      '127.0.0.1',
    ],
  },
})
