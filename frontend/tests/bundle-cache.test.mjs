import assert from 'node:assert/strict'
import { test } from 'node:test'
import { build } from 'vite'

test('只有本次构建的带哈希脚本和样式能长期缓存', async () => {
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
  assert.equal(headers.source, files.sort().map(file =>
    `/${file}\n  Cache-Control: public, max-age=31536000, immutable\n`).join(''))
})
