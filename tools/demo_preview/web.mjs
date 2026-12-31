// run.py 从 frontend/ 启动，使用项目原有的 React 插件、后台路由和代理配置。
import { createRequire } from 'node:module'
import { resolve } from 'node:path'

const require = createRequire(resolve('package.json'))
const { createServer } = require('vite')
const { dependencies } = require('./package.json')
const [web, api, cacheDir] = process.argv.slice(2)
const server = await createServer({
  mode: 'demo',
  envDir: false,
  configLoader: 'runner',
  cacheDir,
  // 预览可能在首页返回后立即关闭。只预打包已知依赖，不在后台扫描页面。
  optimizeDeps: { noDiscovery: true, include: [...Object.keys(dependencies), 'react-dom/client'] },
  server: {
    host: '127.0.0.1',
    port: Number(web),
    strictPort: true,
    fs: { allow: [process.cwd(), cacheDir] },
  },
  plugins: [{
    name: 'demo-api-port',
    configResolved(config) {
      const proxies = Object.entries(config.server.proxy ?? {})
      if (proxies.length !== 2 || !proxies.some(([key]) => key === '/api/v1')
        || !proxies.some(([key]) => key.startsWith('^/admin'))) {
        throw Error('请核对 vite.config.ts 中的 API 与后台代理')
      }
      for (const [, proxy] of proxies) {
        proxy.target = 'http://127.0.0.1:' + api
      }
    },
  }],
})
await server.listen()
