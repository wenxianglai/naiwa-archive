const SITE = 'https://naiwa-archive.com'
const PREFIX = '/api/v1/'
const revision = 'x-naiwa-revision'
const mediaRevision = 'x-naiwa-media-revision'
const media = 'x-naiwa-media'
const pngSignature = [137, 80, 78, 71, 13, 10, 26, 10]
const actions = new Map(['register', 'login', 'reset-password'].map(name => [PREFIX + 'auth/' + name, name]))
const privateHeaders = {
  'Cache-Control': 'private, no-store',
  'X-Content-Type-Options': 'nosniff',
  'X-Frame-Options': 'DENY',
  'Referrer-Policy': 'no-referrer',
  'Permissions-Policy': 'camera=(), microphone=(), geolocation=()',
  'Content-Security-Policy': "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'",
  'Strict-Transport-Security': 'max-age=31536000',
  'Cross-Origin-Resource-Policy': 'same-origin',
}

function fail(status, code = 'INTERNAL_ERROR', message = '服务暂时不可用') {
  return Response.json({error: {code, message}}, {status, headers: privateHeaders})
}

function anonymous(request) {
  return request.method === 'GET' && !['authorization', 'cookie', 'range', 'proxy-authorization']
    .some(name => request.headers.has(name))
}

function policy(url, withMediaRevision) {
  const path = url.pathname.slice(PREFIX.length)
  const query = url.searchParams
  const fields = ['limit', 'cursor']
  let ttl
  if (path === 'memes') {
    ttl = query.get('sort') === 'likes' ? 30 : 60
    fields.push('tag', 'series', 'sort', 'media_type', 'tag_mode', 'mode', 'exclude_tag', 'min_likes', 'max_likes', 'added_before', 'added_after')
  } else if (/^users\/[1-9]\d*$/.test(path)) {
    fields.push('tab', 'include_comments')
    ttl = 30
  } else if (/^memes\/[1-9]\d*\/related$/.test(path)) {
    ttl = 120
  } else if (!url.search && (/^memes\/[1-9]\d*$/.test(path) || ['tags', 'series', 'categories'].includes(path))) {
    ttl = path.startsWith('memes/') ? 120 : 300
  } else return null
  const seen = new Set()
  for (const name of query.keys()) {
    if (!fields.includes(name) || (seen.has(name) && !['tag', 'exclude_tag'].includes(name))) return null
    seen.add(name)
  }
  // 同名标签保持原顺序，回源和缓存使用同一份查询。
  query.sort()
  // The same database revision can describe two different response shapes.
  const space = withMediaRevision ? '/_edge/v1-media/' : '/_edge/v1/'
  return { key: new Request(SITE + space + path + url.search), ttl }
}

async function challenge(request, env, action, ip) {
  const token = request.headers.get('X-Turnstile-Token')
  if (!token || token.length > 2048 || !env.TURNSTILE_SECRET) return false
  const check = await fetch('https://challenges.cloudflare.com/turnstile/v0/siteverify', {
    method: 'POST', redirect: 'manual', signal: AbortSignal.timeout(5000),
    headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({secret: env.TURNSTILE_SECRET, response: token, remoteip: ip}),
  })
  if (!check.ok) return false
  const result = await check.json()
  return result.success === true && result.hostname === 'naiwa-archive.com' && result.action === action
}

function save(ctx, key, response, ttl) {
  const copy = new Response(response.clone().body, {headers: response.headers})
  copy.headers.set('Cache-Control', 'public, max-age=' + ttl)
  ctx.waitUntil(caches.default.put(key, copy).catch(() => console.warn('缓存写入失败')))
}

function deliver(response) {
  const headers = new Headers(response.headers)
  headers.delete(revision)
  headers.delete(media)
  for (const [name, value] of Object.entries(privateHeaders)) headers.set(name, value)
  return new Response(response.body, {status: response.status, headers})
}

async function hasPngSignature(response) {
  if (!response.body) return false
  // 只从流的副本检查签名，不缓冲整份对象，分块可以切在签名中间。
  const reader = response.clone().body.getReader()
  let offset = 0
  try {
    while (true) {
      const {value, done} = await reader.read()
      if (done) return false
      for (const byte of value) {
        if (byte !== pngSignature[offset++]) return false
        if (offset === pngSignature.length) return true
      }
    }
  } catch {
    return false
  } finally {
    // 两个分支共用底层流，等待副本取消会阻塞原响应的消费。
    reader.cancel().catch(() => {})
  }
}

async function image(request, env, ctx, origin, id) {
  const name = origin.headers.get(media)
  const match = /^archive\/[a-f0-9]{64}\/(original|320|640)\.(jpg|png|gif)$/.exec(name)
  if (!match) return fail(502)
  const [, size, extension] = match
  const sizes = new URL(request.url).searchParams.getAll('size')
  if (sizes.length > 1) return fail(422, 'INVALID_ARGUMENT', '请求参数不合法')
  const requested = sizes[0] ?? 'original'
  // 仅静态小图可复用原件，封面请求永远不能命中 GIF。
  if (size !== 'original' && size !== requested) return fail(502)
  if (extension === 'gif' && (size !== 'original' || requested !== 'original')) return fail(502)
  const type = {jpg: 'image/jpeg', png: 'image/png', gif: 'image/gif'}[extension]
  const key = new Request(SITE + '/_edge/' + name)
  const share = anonymous(request)
  const checkPng = extension === 'png' && requested !== 'original'
  let response = share && await caches.default.match(key)
  if (response && (response.status !== 200 || response.headers.get('Content-Type') !== type
      || (checkPng && !await hasPngSignature(response)))) {
    response.body?.cancel().catch(() => {})
    await caches.default.delete(key).catch(() => console.warn('缓存清除失败'))
    response = null
  }
  if (!response) {
    const object = await env.MEDIA.get(name)
    if (!object) return fail(503, 'INTERNAL_ERROR', '图片正在同步，请稍后再试')
    const stored = object.httpMetadata?.contentType?.split(';', 1)[0].trim().toLowerCase()
    const gifMismatch = stored && stored !== type && (stored === 'image/gif' || type === 'image/gif')
    response = new Response(object.body, {headers: {'Content-Type': type}})
    if (gifMismatch || (checkPng && !await hasPngSignature(response))) {
      response.body?.cancel().catch(() => {})
      return fail(502)
    }
    if (share) save(ctx, key, response, 86400)
  }
  const result = deliver(response)
  const disposition = origin.headers.get('Content-Disposition') === 'attachment' ? 'attachment' : 'inline'
  result.headers.set('Content-Disposition', disposition + '; filename="naiwa-' + id + '.' + extension + '"')
  return result
}

async function handle(request, env, ctx) {
  const url = new URL(request.url)
  if (url.protocol === 'http:') return Response.redirect(SITE + url.pathname + url.search, 308)
  if (url.origin !== SITE || /^\/(admin|_edge)(?:\/|$)/.test(url.pathname)) return fail(404, 'NOT_FOUND', '找不到页面')
  if (!url.pathname.startsWith(PREFIX)) {
    if (/^\/api(?:\/|$)/.test(url.pathname)) return fail(404, 'NOT_FOUND', '找不到接口')
    return env.ASSETS.fetch(request)
  }
  const ip = request.headers.get('CF-Connecting-IP')
  if (!ip || !/^https:\/\/[a-z0-9-]+\.up\.railway\.app$/.test(env.RAILWAY_ORIGIN)
      || !/^[A-Za-z0-9_-]{32,128}$/.test(env.ORIGIN_SECRET)) return fail(503)
  if (url.href.length > 4096 || !/^\/api\/v1\/[a-zA-Z0-9/-]+$/.test(url.pathname)) return fail(400, 'INVALID_ARGUMENT', '网址不合法')
  const write = !['GET', 'HEAD', 'OPTIONS'].includes(request.method)
  const picture = url.pathname.match(/^\/api\/v1\/memes\/(\d+)\/image$/)
  const headers = new Headers({'X-Naiwa-Origin': env.ORIGIN_SECRET, 'X-Naiwa-IP': ip})
  if (write && request.headers.get('Origin') !== SITE) return fail(403, 'FORBIDDEN', '请求来源不允许')
  if (!picture && !(await env.LIMIT.limit({key: ip})).success) {
    const limited = fail(429, 'RATE_LIMITED', '请求过于频繁')
    limited.headers.set('Retry-After', '60')
    return limited
  }
  // 没有凭据时，当前账号接口一定返回未登录。带 Origin 的请求仍交给源站处理跨域。
  if (url.href === SITE + PREFIX + 'me' && anonymous(request) && !request.headers.has('origin')) {
    const guest = fail(401, 'AUTH_REQUIRED', '请先登录')
    guest.headers.set('Vary', 'Origin')
    return guest
  }
  const action = actions.get(url.pathname)
  if (action && request.method === 'POST') {
    if (!await challenge(request, env, action, ip)) return fail(403, 'CHALLENGE_FAILED', '验证失败，请重试')
    headers.set('X-Naiwa-Verified', '1')
  }
  const withMediaRevision = request.method === 'GET' && request.headers.get(mediaRevision) === '1'
  if (withMediaRevision) headers.set(mediaRevision, '1')
  const rule = anonymous(request) && policy(url, withMediaRevision)
  const cached = rule && await caches.default.match(rule.key)
  if (rule) {
    headers.set('X-Naiwa-Public', '1')
    if (cached) headers.set(revision, cached.headers.get(revision))
  } else {
    for (const name of ['cookie', 'authorization', 'content-type', 'origin']) {
      if (request.headers.has(name)) headers.set(name, request.headers.get(name))
    }
  }
  const response = await fetch(env.RAILWAY_ORIGIN + url.pathname + url.search, {
    method: request.method, headers, body: request.body, redirect: 'manual',
    cache: 'no-store', signal: AbortSignal.timeout(14000),
  })
  if (cached && response.status === 304) return deliver(cached)
  if (response.status >= 300 && response.status < 400) {
    const location = new URL(response.headers.get('location') || '/', env.RAILWAY_ORIGIN)
    if (location.origin !== env.RAILWAY_ORIGIN || !location.pathname.startsWith(PREFIX)) return fail(502)
    return new Response(null, {status: response.status, headers: {...privateHeaders, Location: location.pathname + location.search}})
  }
  if (picture && response.status === 200) return image(request, env, ctx, response, picture[1])
  // Starlette 在回源请求不带 Origin 时也会返回 Vary: Origin。
  const vary = response.headers.get('vary')
  if (rule && response.status === 200 && /^[0-9a-f]{32}$/.test(response.headers.get(revision))
      && response.headers.get('content-type')?.startsWith('application/json')
      && !/private|no-store/i.test(response.headers.get('cache-control') || '')
      && !response.headers.has('set-cookie') && !headers.has('origin')
      && !response.headers.has('access-control-allow-origin')
      && !response.headers.has('access-control-allow-credentials')
      && (vary === null || vary.toLowerCase() === 'origin')) {
    save(ctx, rule.key, response, rule.ttl)
  }
  return deliver(response)
}

export default {
  async fetch(request, env, ctx) {
    try {
      return await handle(request, env, ctx)
    } catch {
      return fail(502)
    }
  },
}
