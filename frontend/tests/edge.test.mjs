import { test } from 'node:test'
import assert from 'node:assert/strict'
import worker from '../../edge/worker.mjs'

const site = 'https://naiwa-archive.com'
const origin = 'https://demo.up.railway.app'
const key = 'a'.repeat(32)
const png = Buffer.from('iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR4nGPQ2MLwHwADwAHcSTTuEgAAAABJRU5ErkJggg==', 'base64')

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
    delete: async req => entries.delete(req.url),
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

test('访客查询当前账号先限流，未登录的回复不回源、不缓存', async t => {
  const {call, env, entries, requests} = setup(t, () => Response.json({}))
  const path = '/api/v1/me'
  const reply = await call(path)
  assert.equal(reply.status, 401)
  assert.deepEqual(await reply.json(), {error: {code: 'AUTH_REQUIRED', message: '请先登录'}})
  assert.equal(reply.headers.get('cache-control'), 'private, no-store')
  assert.equal(reply.headers.get('vary'), 'Origin')
  assert.equal(reply.headers.has('set-cookie'), false)
  env.LIMIT.limit = async () => ({success: false})
  const limited = await call(path)
  assert.equal(limited.status, 429)
  assert.equal(limited.headers.get('retry-after'), '60')
  assert.equal((await call(path, {'CF-Connecting-IP': ''})).status, 503)
  assert.equal(requests.length, 0)
  assert.equal(entries.size, 0)
})

test('带凭据、跨域、带参数或其他方法的账号请求仍回源', async t => {
  const {call, entries, requests} = setup(t, () => Response.json({data: {id: 17}}))
  const path = '/api/v1/me'
  const cookie = 'naiwa_session=' + 'a'.repeat(43)
  assert.deepEqual(await (await call(path, {cookie})).json(), {data: {id: 17}})
  assert.equal(requests[0].headers.get('cookie'), cookie)
  for (const headers of [
    {cookie: ''}, {cookie: 'invalid'}, {authorization: ''}, {'proxy-authorization': 'test'},
    {range: 'bytes=0-1'}, {Origin: site}, {Origin: 'https://other.test'},
  ]) assert.equal((await call(path, headers)).status, 200)
  for (const suffix of ['?', '?q=1&q=2', '/', '/likes']) assert.equal((await call(path + suffix)).status, 200)
  for (const method of ['HEAD', 'OPTIONS']) assert.equal((await call(path, {}, method)).status, 200)
  assert.equal((await call(path, {Origin: site}, 'PATCH')).status, 200)
  assert.equal(entries.size, 0)
})

test('媒体版本按需回源，新旧响应不能共用同一份 304 缓存', async t => {
  const {call, entries, requests} = setup(t, req => {
    if (req.headers.get('x-naiwa-revision') === key) return new Response(null, {status: 304})
    const versioned = req.headers.get('x-naiwa-media-revision') === '1'
    return Response.json({versioned}, {headers: {'X-Naiwa-Revision': key}})
  })
  const headers = {'X-Naiwa-Media-Revision': '1'}
  for (const path of ['memes', 'memes/7', 'memes/7/related', 'categories']) {
    const url = '/api/v1/' + path
    for (const versioned of [false, true, false, true]) {
      assert.deepEqual(await (await call(url, versioned ? headers : {})).json(), {versioned})
    }
    assert.deepEqual(requests.slice(-4).map(r => r.headers.get('x-naiwa-revision')), [null, null, key, key])
  }
  assert.deepEqual(await (await call('/api/v1/me/likes', {...headers, cookie: 'test'})).json(), {versioned: true})
  assert.deepEqual(await (await call('/api/v1/memes?q=9', headers)).json(), {versioned: true})
  assert.equal(entries.size, 8)
})

test('已缓存原图仍核对版本，旧版本 409 不读对象也不返回缓存字节', async t => {
  const path = '/api/v1/memes/7/image?size=original&revision=' + key
  let changed = false
  const {call, env, requests} = setup(t, () => changed
    ? Response.json({error: {code: 'MEDIA_CHANGED'}}, {status: 409})
    : new Response(null, {headers: {'X-Naiwa-Media': 'archive/' + key.repeat(2) + '/original.jpg'}}))
  let reads = 0
  env.MEDIA.get = async () => { reads++; return {body: 'jpeg'} }
  assert.equal(await (await call(path)).text(), 'jpeg')
  changed = true
  const stale = await call(path)
  assert.equal(stale.status, 409)
  assert.equal((await stale.json()).error.code, 'MEDIA_CHANGED')
  assert.match(stale.headers.get('cache-control'), /no-store/)
  assert.equal(reads, 1)
  assert.deepEqual(requests.map(r => r.url), [origin + path, origin + path])
})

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

test('匿名分类回源不带 Origin，保留 Vary 并在每次命中时校验版本', async t => {
  const {call, requests} = setup(t, req => req.headers.get('x-naiwa-revision') === key
    ? new Response(null, {status: 304})
    : Response.json({tags: [], series: []}, {headers: {'X-Naiwa-Revision': key, Vary: 'Origin'}}))
  for (const origin of [site, 'https://other.test', site]) {
    const result = await call('/api/v1/categories', {Origin: origin})
    assert.deepEqual(await result.json(), {tags: [], series: []})
    assert.equal(result.headers.get('vary'), 'Origin')
    assert.equal(result.headers.has('access-control-allow-origin'), false)
    assert.equal(result.headers.has('x-naiwa-revision'), false)
  }
  assert.deepEqual(requests.map(req => req.headers.get('x-naiwa-revision')), [null, key, key])
  assert.ok(requests.every(req => !req.headers.has('origin')))
})

test('其他 Vary、跨域授权和私有回复均不写入共享缓存', async t => {
  let extra
  const {call, entries} = setup(t, () => Response.json({}, {headers: {
    'X-Naiwa-Revision': key, Vary: 'Origin', ...extra,
  }}))
  for (extra of [
    {Vary: '*'}, {Vary: 'Cookie'}, {Vary: 'Origin, Accept-Encoding'}, {Vary: 'Origin, Origin'},
    {'Access-Control-Allow-Origin': site}, {'Access-Control-Allow-Credentials': 'true'},
    {'Set-Cookie': 'a=b'}, {'Cache-Control': 'private'}, {'Cache-Control': 'no-store'},
  ]) {
    assert.equal((await call('/api/v1/categories')).status, 200)
    assert.equal(entries.size, 0)
  }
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

test('GIF、静态和全部列表使用独立缓存，重复筛选参数交源站校验', async t => {
  const {call, entries, requests} = setup(t, req => {
    const types = new URL(req.url).searchParams.getAll('media_type')
    if (types.length > 1) return new Response(null, {status: 422})
    if (req.headers.get('x-naiwa-revision') === key) return new Response(null, {status: 304})
    return Response.json({type: types[0] ?? 'all'}, {headers: {'X-Naiwa-Revision': key}})
  })
  const path = '/api/v1/memes?limit=20'
  for (const type of ['all', 'gif', 'static']) {
    const reply = await call(path + (type === 'all' ? '' : '&media_type=' + type))
    assert.deepEqual(await reply.json(), {type})
    assert.equal(requests.at(-1).headers.get('x-naiwa-revision'), null)
  }
  assert.deepEqual(await (await call('/api/v1/memes?media_type=gif&limit=20')).json(), {type: 'gif'})
  assert.equal(requests.at(-1).headers.get('x-naiwa-revision'), key)
  assert.equal((await call(path + '&media_type=gif&media_type=static')).status, 422)
  assert.equal(requests.at(-1).headers.has('x-naiwa-public'), false)
  assert.equal(entries.size, 3)
})

test('GIF 原件与两份 PNG 分开缓存，下载保留字节，换图和下架立即生效', async t => {
  const path = '/api/v1/memes/3001/image'
  const gif = Buffer.from('R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAICRAEAOw==', 'base64')
  let folder = 'archive/' + 'a'.repeat(64) + '/'
  const {call, env, entries} = setup(t, req => {
    if (!folder) return new Response(null, {status: 404})
    const query = new URL(req.url).searchParams
    const size = query.get('size') ?? 'original'
    return new Response(null, {headers: {
      'X-Naiwa-Media': folder + (size === 'original' ? 'original.gif' : size + '.png'),
      'Content-Disposition': query.has('download') ? 'attachment' : 'inline',
    }})
  })
  const reads = []
  env.MEDIA.get = async name => {
    reads.push(name)
    return name.endsWith('.gif') ? {body: gif, httpMetadata: {contentType: 'image/gif'}} : {body: png}
  }
  for (const size of ['320', '640']) {
    const cover = await call(path + '?size=' + size)
    assert.equal(cover.headers.get('content-type'), 'image/png')
    assert.equal(cover.headers.get('content-disposition'), 'inline; filename="naiwa-3001.png"')
    assert.deepEqual(Buffer.from(await cover.arrayBuffer()), png)
  }
  assert.deepEqual(reads, [folder + '320.png', folder + '640.png'])
  // A browser refresh after replacement still uses the authorized content-addressed object.
  assert.deepEqual(Buffer.from(await (await call(path + '?size=320&v=7')).arrayBuffer()), png)
  assert.equal(reads.length, 2)
  for (const [query, disposition] of [['?size=original', 'inline'], ['?download=true', 'attachment'], ['', 'inline']]) {
    const original = await call(path + query)
    assert.equal(original.headers.get('content-type'), 'image/gif')
    assert.equal(original.headers.get('content-disposition'), disposition + '; filename="naiwa-3001.gif"')
    assert.equal(original.headers.get('cache-control'), 'private, no-store')
    assert.equal(original.headers.get('x-content-type-options'), 'nosniff')
    assert.equal(original.headers.get('cross-origin-resource-policy'), 'same-origin')
    assert.equal(original.headers.has('x-naiwa-media'), false)
    assert.deepEqual(Buffer.from(await original.arrayBuffer()), gif)
  }
  assert.equal(entries.size, 3)
  assert.equal(reads.length, 3)
  assert.equal((await call(path + '?size=320&download=true')).headers.get('content-disposition'),
    'attachment; filename="naiwa-3001.png"')
  assert.equal((await call(path, {cookie: 'test'})).status, 200)
  assert.equal(reads.length, 4)
  folder = 'archive/' + 'b'.repeat(64) + '/'
  assert.deepEqual(Buffer.from(await (await call(path + '?size=320&v=7')).arrayBuffer()), png)
  assert.equal(reads.at(-1), folder + '320.png')
  assert.deepEqual(Buffer.from(await (await call(path + '?size=320')).arrayBuffer()), png)
  assert.equal(reads.at(-1), folder + '320.png')
  assert.equal((await call(path)).status, 200)
  assert.equal(reads.at(-1), folder + 'original.gif')
  folder = ''
  for (const query of ['', '?size=320', '?size=640', '?size=320&v=7', '?download=true']) {
    assert.equal((await call(path + query)).status, 404)
  }
  assert.equal(reads.length, 6)
})

test('Worker 拒绝非法对象和以动图代替封面，缺图不回退，重试可恢复', async t => {
  const path = '/api/v1/memes/5/image'
  const folder = 'archive/' + 'a'.repeat(64) + '/'
  let file
  const {call, env, entries} = setup(t, () => new Response(null, {headers: {'X-Naiwa-Media': folder + file}}))
  const reads = []
  env.MEDIA.get = async name => { reads.push(name); return null }
  for (file of ['320.gif', '640.gif', 'original.gif', '640.png', '320.webp', '320.png/../original.gif']) {
    assert.equal((await call(path + '?size=320')).status, 502)
  }
  for (file of ['320.gif', '640.gif', 'original.webp', 'original.GIF', 'original.gif.txt']) {
    assert.equal((await call(path)).status, 502)
  }
  file = 'original.gif'
  for (const query of ['?size=320&size=original', '?size=original&size=640']) {
    assert.equal((await call(path + query)).status, 422)
  }
  assert.deepEqual(reads, [])
  file = '320.png'
  assert.equal((await call(path + '?size=320')).status, 503)
  assert.deepEqual(reads, [folder + file])
  env.MEDIA.get = async () => ({body: 'wrong', httpMetadata: {contentType: 'image/gif'}})
  assert.equal((await call(path + '?size=320')).status, 502)
  assert.equal(entries.size, 0)
  env.MEDIA.get = async name => ({body: name.endsWith('.png') ? png : name})
  entries.set(site + '/_edge/' + folder + file, new Response('wrong', {headers: {'Content-Type': 'image/gif'}}))
  assert.deepEqual(Buffer.from(await (await call(path + '?size=320')).arrayBuffer()), png)
  file = 'original.jpg'
  assert.equal(await (await call(path + '?size=640')).text(), folder + file)
  file = 'original.png'
  assert.deepEqual(Buffer.from(await (await call(path + '?size=640')).arrayBuffer()), png)
})

test('PNG 封面拒绝无类型或伪装成 PNG 的 GIF 和短签名，修复后即能缓存', async t => {
  let file
  const folder = 'archive/' + 'a'.repeat(64) + '/'
  const {call, env, entries} = setup(t, () => new Response(null, {headers: {'X-Naiwa-Media': folder + file}}))
  for (file of ['320.png', '640.png', 'original.png']) {
    const path = '/api/v1/memes/5/image?size=' + (file === '640.png' ? '640' : '320')
    const cacheKey = site + '/_edge/' + folder + file
    for (const bad of [
      {body: 'GIF89a...'},
      {body: 'GIF87a...', httpMetadata: {contentType: 'image/png'}},
      {body: png.subarray(0, 7)},
      {body: new Uint8Array([...png.subarray(0, 7), 0])},
    ]) {
      env.MEDIA.get = async () => bad
      const result = await call(path)
      assert.equal(result.status, 502)
      assert.equal(result.headers.get('cache-control'), 'private, no-store')
      assert.equal(entries.has(cacheKey), false)
    }
    let reads = 0
    env.MEDIA.get = async () => {
      reads++
      return {body: new ReadableStream({ start(controller) {
        controller.enqueue(png.subarray(0, 3))
        controller.enqueue(png.subarray(3, 7))
        controller.enqueue(png.subarray(7))
        controller.close()
      } })}
    }
    for (let i = 0; i < 2; i++) {
      const valid = await call(path)
      assert.equal(valid.headers.get('content-type'), 'image/png')
      assert.deepEqual(Buffer.from(await valid.arrayBuffer()), png)
    }
    assert.equal(reads, 1)
    assert.ok(entries.has(cacheKey))
  }
})

test('已缓存的错误 PNG 封面重新读取私有对象，带凭据、Range 和 HEAD 请求绕过缓存仍检查签名', async t => {
  const path = '/api/v1/memes/5/image?size=320'
  const name = 'archive/' + 'a'.repeat(64) + '/320.png'
  const cacheKey = site + '/_edge/' + name
  const {call, env, entries} = setup(t, () => new Response(null, {headers: {'X-Naiwa-Media': name}}))
  entries.set(cacheKey, new Response('GIF89a...', {headers: {'Content-Type': 'image/png'}}))
  let reads = 0
  env.MEDIA.get = async () => {
    reads++
    return {body: png}
  }
  for (let i = 0; i < 2; i++) {
    assert.deepEqual(Buffer.from(await (await call(path)).arrayBuffer()), png)
  }
  assert.equal(reads, 1)
  env.MEDIA.get = async () => ({body: 'GIF89a...'})
  assert.equal((await call(path, {cookie: 'test'})).status, 502)
  assert.equal((await call(path, {range: 'bytes=0-1'})).status, 502)
  assert.equal((await call(path, {}, 'HEAD')).status, 502)
  assert.deepEqual(Buffer.from(await (await call(path)).arrayBuffer()), png)
})

test('缓存和 R2 签名都错误时清理缓存，并在开头就停止读取对象', async t => {
  const name = 'archive/' + 'a'.repeat(64) + '/640.png'
  const {call, env, entries} = setup(t, () => new Response(null, {headers: {'X-Naiwa-Media': name}}))
  entries.set(site + '/_edge/' + name, new Response('GIF89a...', {headers: {'Content-Type': 'image/png'}}))
  let chunks = 0
  let cancelled = false
  env.MEDIA.get = async () => ({body: new ReadableStream({
    pull(controller) {
      controller.enqueue(Buffer.from('GIF89a...'))
      if (++chunks === 100) controller.close()
    },
    cancel() { cancelled = true },
  })})
  assert.equal((await call('/api/v1/memes/5/image?size=640')).status, 502)
  assert.equal(entries.size, 0)
  assert.ok(cancelled && chunks < 100)
})

test('边缘生成的错误、回源结果和图片均使用 API 浏览器安全策略', async t => {
  const {call} = setup(t, req => req.url.endsWith('/image')
    ? new Response(null, {headers: {'x-naiwa-media': 'archive/' + key.repeat(2) + '/original.jpg'}})
    : Response.json({ok: true}))
  for (const [path, status] of [['/api/v1/me', 401], ['/api/v1/tags', 200], ['/api/v1/memes/1/image', 200]]) {
    const res = await call(path)
    assert.equal(res.status, status)
    assert.equal(res.headers.get('X-Frame-Options'), 'DENY')
    assert.equal(res.headers.get('Referrer-Policy'), 'no-referrer')
    assert.equal(res.headers.get('Permissions-Policy'), 'camera=(), microphone=(), geolocation=()')
    assert.equal(res.headers.get('Content-Security-Policy'),
      "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
  }
})
