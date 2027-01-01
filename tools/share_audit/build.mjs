// 只构建临时目录里的 Git 跟踪文件。依赖沿用 frontend/node_modules。
import { execFileSync } from 'node:child_process'
import { copyFileSync, mkdirSync, readFileSync, realpathSync, rmdirSync, symlinkSync, unlinkSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, resolve } from 'node:path'

const [root, ...pages] = process.argv.slice(2)
// 直接运行这个辅助脚本也不能覆盖已有目录。
mkdirSync(root)
globalThis.fetch = () => { throw Error('审计禁止回源') }
const { build } = createRequire(resolve('package.json'))('vite')
const paths = execFileSync('git', ['ls-files', '-z', '--', 'src', 'public', 'demo/comments.json',
  'index.html', 'naiwa.ts', 'package.json', 'vite.config.ts', 'tsconfig.json'], { encoding: 'utf8' })
for (const path of paths.split('\0')) {
  if (!path || /(^|\/)\.env(\.|$)/.test(path)) continue
  if (realpathSync(path) !== resolve(path)) throw Error('前端输入不能是符号链接')
  const target = resolve(root, path)
  mkdirSync(dirname(target), { recursive: true })
  copyFileSync(path, target)
}
const modules = resolve(root, 'node_modules')
symlinkSync(resolve('node_modules'), modules, 'junction')
try {
  await build({ root, envDir: false, configLoader: 'runner', cacheDir: resolve(root, '.vite'), logLevel: 'error' })
} finally {
  // 只移除链接本身，不递归删除依赖。
  if (process.platform === 'win32') rmdirSync(modules)
  else unlinkSync(modules)
}

// 显式调用 Worker，不模拟平台对静态资源和 Worker 的调度。Request 仅作为内存对象。
const { default: worker } = await import('../../edge/worker.mjs')
const html = readFileSync(resolve(root, 'dist/index.html'))
const checks = {}
for (const path of pages) {
  let asset = null
  const ASSETS = {
    fetch(request) {
      asset = new URL(request.url).pathname
      return new Response(html, { headers: { 'Content-Type': 'text/html' } })
    },
  }
  const request = new Request('https://naiwa-archive.com' + path, { headers: { 'Sec-Fetch-Mode': 'navigate' } })
  const reply = await worker.fetch(request, { ASSETS })
  checks[path] = { status: reply.status, asset, sameHTML: html.equals(await reply.bytes()) }
}
process.stdout.write(JSON.stringify(checks))
