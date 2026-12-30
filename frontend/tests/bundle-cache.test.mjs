import assert from 'node:assert/strict'
import { test } from 'node:test'
import { build } from 'vite'

test('只有带哈希的脚本和样式能长期缓存，首页插图只缓存五分钟', async () => {
  const { output } = await build({
    root: import.meta.dirname + '/..',
    logLevel: 'silent',
    build: { write: false },
  })
  const files = output.map(file => file.fileName).filter(name => /\.(js|css)$/.test(name))
  assert.ok(files.some(name => name.endsWith('.js')))
  assert.ok(files.some(name => name.endsWith('.css')))
  for (const file of files) assert.match(file, /^assets\/[\w-]+-[\w-]{8}\.(js|css)$/)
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
  assert.equal(headers.source, bundles + illustrations)
})
