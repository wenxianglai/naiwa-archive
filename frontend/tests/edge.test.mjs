import { test } from 'node:test'
import assert from 'node:assert/strict'
import worker from '../../edge/worker.mjs'

const site = 'https://naiwa-archive.com'
const origin = 'https://demo.up.railway.app'
const key = 'a'.repeat(32)

function setup(t, server) {
  const entries = new Map()
  const pending = []
  const requests = []
  const env = {
    RAILWAY_ORIGIN: origin, ORIGIN_SECRET: key, TURNSTILE_SECRET: 'test',
    LIMIT: { limit: async () => ({success: true}) },
    MEDIA: { get: async name => ({ body: 'r2:' + name }) },
  }
  const previous = globalThis.caches
  globalThis.caches = { default: {
    match: async req => entries.get(req.url)?.clone(),
    put: async (req, res) => entries.set(req.url, res),
  } }
  t.after(() => { globalThis.caches = previous })
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    const req = new Request(url, init)
    requests.push(req)
    return server(req)
  })
  async function call(path, headers = {}, method = 'GET') {
    const request = new Request(site + path, {method, headers: {'CF-Connecting-IP': '192.0.2.1', ...headers}})
    const res = await worker.fetch(request, env, { waitUntil: task => pending.push(task) })
    await Promise.all(pending)
    return res
  }
  return { entries, requests, call, env }
}

test('排行按规范化查询缓存，数据库版本变化或服务不可用时不发旧数据', async t => {
  let version = key
  const {call, entries, requests} = setup(t, req => {
    if (!version) throw Error()
    if (req.headers.get('x-naiwa-revision') === version) return new Response(null, {status: 304})
    return Response.json({version}, {headers: {'X-Naiwa-Revision': version}})
  })
  const path = '/api/v1/memes?sort=likes&limit=20'
  assert.deepEqual(await (await call(path)).json(), {version})
  const hit = await call('/api/v1/memes?limit=20&sort=likes')
  assert.deepEqual(await hit.json(), {version})
  assert.match(hit.headers.get('cache-control'), /no-store/)
  assert.equal(entries.size, 1)
  assert.equal(requests[1].headers.get('x-naiwa-revision'), key)
  version = 'b'.repeat(32)
  assert.deepEqual(await (await call(path)).json(), {version})
  version = ''
  assert.equal((await call(path)).status, 502)
})

test('凭据、私有接口、搜索、重复参数、未知参数和设置 Cookie 的回复不写缓存', async t => {
  const {call, entries, requests} = setup(t, req => Response.json({}, {headers: {
    'X-Naiwa-Revision': key, ...(req.url.endsWith('tags') ? {'Set-Cookie': 'x=y'} : {}),
  }}))
  for (const path of ['me','me/likes','memes/1/comments','memes?q=test','memes?x=y','memes?limit=1&limit=2','tags']) {
    await call('/api/v1/' + path)
  }
  for (const header of ['authorization', 'cookie', 'range']) {
    await call('/api/v1/memes', {[header]: 'test', 'X-Naiwa-Public': '1', 'X-Naiwa-Verified': '1'})
    assert.equal(requests.at(-1).headers.has('x-naiwa-public'), false)
    assert.equal(requests.at(-1).headers.has('x-naiwa-verified'), false)
  }
  assert.equal(entries.size, 0)
  assert.equal((await call('/admin/')).status, 404)
})

test('每次取图都核对可见性，下架后不再读取缓存对象', async t => {
  let visible = true
  const name = 'archive/' + 'a'.repeat(64) + '/320.jpg'
  const {call, entries} = setup(t, () => visible
    ? new Response(null, {headers: {'X-Naiwa-Media': name, 'Content-Disposition': 'inline'}})
    : Response.json({}, {status: 404}))
  const path = '/api/v1/memes/5/image?size=320'
  assert.equal(await (await call(path)).text(), 'r2:' + name)
  assert.equal(entries.size, 1)
  visible = false
  assert.equal((await call(path)).status, 404)
})

test('公开主页、标签和分类分别设置时效，源站禁用缓存时不存副本', async t => {
  const {call, entries} = setup(t, req => Response.json({}, {headers: {
    'X-Naiwa-Revision': key, 'Cache-Control': req.url.endsWith('/9') ? 'private, no-store' : 'no-cache',
  }}))
  for (const path of ['users/10', 'tags', 'series', 'categories', 'memes/9']) await call('/api/v1/' + path)
  assert.deepEqual(Array.from(entries.values(), response => response.headers.get('cache-control')),
    ['public, max-age=30', 'public, max-age=300', 'public, max-age=300', 'public, max-age=300'])
  assert.equal((await call('/_edge/v1/users/10')).status, 404)
})

test('注册需要正确站点和动作的一次验证，源站只收到受信任的请求头', async t => {
  let hostname = 'other.test'
  const {call, requests} = setup(t, req => req.url.startsWith(origin)
    ? Response.json({}, {headers: {'Set-Cookie': 'sid=test; Secure; HttpOnly'}})
    : Response.json({success: true, action: 'register', hostname}))
  const path = '/api/v1/auth/register'
  const headers = {Origin: site, 'X-Naiwa-Verified': '1', 'X-Naiwa-IP': 'fake'}
  assert.equal((await call(path, headers, 'POST')).status, 403)
  headers['X-Turnstile-Token'] = 'token'
  assert.equal((await call(path, headers, 'POST')).status, 403)
  const verification = requests.at(-1)
  assert.equal(verification.url, 'https://challenges.cloudflare.com/turnstile/v0/siteverify')
  assert.equal(verification.redirect, 'manual')
  assert.deepEqual(await verification.json(), {secret: 'test', response: 'token', remoteip: '192.0.2.1'})
  hostname = 'naiwa-archive.com'
  const result = await call(path, headers, 'POST')
  assert.match(result.headers.get('set-cookie'), /HttpOnly/)
  const sent = requests.at(-1)
  assert.equal(sent.headers.get('x-naiwa-ip'), '192.0.2.1')
  assert.equal(sent.headers.get('x-naiwa-verified'), '1')
  assert.equal(sent.headers.has('x-turnstile-token'), false)
  assert.equal(sent.headers.get('x-naiwa-origin'), key)
})

test('验证服务重定向时禁止跟随，注册请求不能到达源站', async t => {
  const {call, requests} = setup(t, () => Response.redirect('https://other.test/', 307))
  const response = await call('/api/v1/auth/register', {Origin: site, 'X-Turnstile-Token': 'token'}, 'POST')
  assert.equal(response.status, 403)
  assert.equal(requests.length, 1)
})
