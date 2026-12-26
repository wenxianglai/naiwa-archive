// bun run dev：同时启动前端（Vite 5173）和 Mock API（FastAPI 8000），一起结束。
// 没有用 bun run --parallel，因为它在 Windows 上不响应 Ctrl+C（oven-sh/bun#42962）。
import { existsSync } from 'node:fs'

// 有 .venv 就用它。没有就用 uv，它会自动准备 Python 3.11 和依赖。
const venv = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
let python = [venv]
if (!existsSync(venv)) {
  const uv = ['uv', 'run', '--python', '3.11', '--with-requirements', 'backend/requirements.txt']
  // 依赖都已缓存时不联网，断网也能启动。
  if (Bun.spawnSync([...uv, '--offline', 'python', '-V']).success) uv.push('--offline')
  python = [...uv, 'python']
}

const start = (...command) => Bun.spawn(command, {
  stdio: ['inherit', 'inherit', 'inherit'],
  // 子进程不能继承 --no-orphans，否则在 macOS 和 Linux 上，Ctrl+C 只会传给 Vite。
  env: { ...process.env, BUN_FEATURE_FLAG_NO_ORPHANS: '0' },
})
const frontend = start('bun', 'run', '--cwd', 'frontend', 'dev')
// 这里要用 app.mock，因为 app.main:app 连的是真实的 PostgreSQL。
const backend = start(...python, '-m', 'uvicorn', 'app.mock:create_mock_app', '--factory',
  '--app-dir', 'backend', '--host', '127.0.0.1', '--port', '8000')

// 子进程也会收到 Ctrl+C，给它们 3 秒收尾，之后由 --no-orphans 强制结束。
let stopping = false
const stop = () => {
  stopping = true
  setTimeout(() => process.exit(), 3000)
}
process.on('SIGINT', stop)
// kill 只发给这一个进程，所以要转告后端。
process.on('SIGTERM', () => {
  stop()
  backend.kill()
})
const code = await Promise.race([frontend.exited, backend.exited])
// Vite 先结束，后端还要删除 Mock 的临时文件。
if (stopping) await backend.exited
process.exit(stopping ? 0 : code)
