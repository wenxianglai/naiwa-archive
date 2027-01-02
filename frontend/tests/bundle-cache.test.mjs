import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { parse } from 'acorn'
import { build } from 'vite'

test('只有带哈希的脚本和样式能长期缓存，首页插图只缓存五分钟', async () => {
  const { output } = await build({
    root: import.meta.dirname + '/..',
    logLevel: 'silent',
    build: {
      write: false,
      // 没有本地图库时，也要覆盖相似图编号表这类带点的文件名。
      rollupOptions: { output: { entryFileNames: 'assets/[name].generated-[hash].js' } },
    },
  })
  const files = output.map(file => file.fileName).filter(name => /\.(js|css)$/.test(name))
  assert.ok(files.some(name => name.includes('.generated-') && name.endsWith('.js')))
  assert.ok(files.some(name => name.endsWith('.css')))
  for (const file of files) assert.match(file, /^assets\/[\w-]+(?:\.[\w-]+)*-[\w-]{8}\.(js|css)$/)
  const headers = output.find(file => file.fileName === '_headers')
  assert.ok(headers)
  const numbered = (prefix, count) => Array.from({ length: count }, (_, i) => `${prefix}-${i + 1}.webp`)
  const images = [
    'logo.svg', 'signin-flag.webp', 'poster-desktop.webp', 'poster-phone.webp',
    ...numbered('float', 16), ...numbered('lineup', 8),
    ...['classic', 'meme', 'scene', 'variant', 'fanart'].flatMap(kind => numbered(`ring-${kind}`, 10)),
  ]
  const bundles = files.sort().map(file =>
    `/${file}\n  Cache-Control: public, max-age=31536000, immutable\n`).join('')
  const illustrations = images.sort().map(file =>
    `/images/${file}\n  Cache-Control: public, max-age=300, must-revalidate\n`).join('')
  const [global, ...cache] = headers.source.split(/(?=^\/)/m)
  assert.equal(cache.join(''), bundles + illustrations)
  assert.ok(global.startsWith('/*\n'))
  assert.match(global, /^  X-Frame-Options: DENY$/m)
  assert.match(global, /^  X-Content-Type-Options: nosniff$/m)
  assert.match(global, /^  Referrer-Policy: no-referrer$/m)
  assert.match(global, /^  Strict-Transport-Security: max-age=31536000$/m)
  const policy = global.match(/^  Content-Security-Policy: (.+)$/m)[1].split('; ')
  assert.ok(policy.includes("script-src 'self' https://challenges.cloudflare.com"))
  assert.ok(policy.includes("default-src 'self'"))
  assert.ok(policy.includes("media-src 'self' blob:"))
  assert.ok(policy.includes("frame-src https://challenges.cloudflare.com"))
  assert.ok(policy.includes("frame-ancestors 'none'"))
  assert.ok(policy.includes("base-uri 'none'"))
  const html = output.find(file => file.fileName === 'index.html').source
  assert.doesNotMatch(html, /<script(?![^>]*\bsrc=)|\son\w+=/i)
  assert.match(html.split('</head>')[0], /<script src="\/preload\.js"><\/script>/)
  // public 下的文件原样进构建，不会经过 Vite 的语法降级。
  parse(readFileSync(new URL('../public/preload.js', import.meta.url), 'utf8'), { ecmaVersion: 2019 })
})
