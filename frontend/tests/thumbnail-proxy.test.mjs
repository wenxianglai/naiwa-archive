import assert from 'node:assert/strict'
import { once } from 'node:events'
import { createServer } from 'node:http'
import { test } from 'node:test'
import { createServer as createVite } from 'vite'
import config from '../vite.config.ts'

async function listen(t, handler) {
  const server = createServer(handler)
  server.listen(0, '127.0.0.1')
  await once(server, 'listening')
  t.after(() => server.close())
  return 'http://127.0.0.1:' + server.address().port
}

test('快速加载缩略图时代理复用连接，仍逐张向接口请求原路径', async t => {
  const sockets = new Set()
  const target = await listen(t, (request, response) => {
    sockets.add(request.socket)
    response.setHeader('Cache-Control', 'private, no-store')
    response.end(request.url)
  })
  const rule = config.server.proxy['/api/v1']
  const vite = await createVite({
    configFile: false,
    optimizeDeps: { noDiscovery: true },
    server: {
      middlewareMode: true, ws: false, watch: null,
      proxy: { '/api/v1': typeof rule === 'string' ? target : { ...rule, target } },
    },
  })
  t.after(() => vite.close())
  const origin = await listen(t, vite.middlewares)
  for (let page = 0; page < 4; page++) {
    await Promise.all(Array.from({ length: 6 }, async (_, i) => {
      const path = `/api/v1/memes/${page * 6 + i + 1}/image?size=640`
      const response = await fetch(origin + path)
      assert.equal(response.status, 200)
      assert.equal(response.headers.get('cache-control'), 'private, no-store')
      assert.equal(await response.text(), path)
    }))
  }
  assert.ok(sockets.size <= 6, `24 张缩略图建立了 ${sockets.size} 条后端连接`)
})
