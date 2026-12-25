// Run from the repository root. Bun loads the local .env before spawning Python.
import { existsSync } from 'node:fs'
import { join } from 'node:path'
import { spawn } from 'node:child_process'

const python = join(import.meta.dir, '..', '.venv',
  process.platform === 'win32' ? 'Scripts/python.exe' : 'bin/python')
if (!existsSync(python)) {
  console.error('请先按 README 创建 .venv 并安装 backend/requirements-dev.txt')
  process.exit(1)
}

const mode = process.argv[2] ?? 'serve'
if (!['serve', 'export'].includes(mode)) {
  console.error('Usage: bun run backend/mock.mjs [serve|export]')
  process.exit(1)
}
const args = mode === 'export'
  ? ['-m', 'scripts.export_contract']
  : ['-m', 'uvicorn', 'app.mock:create_mock_app', '--factory', '--host', '127.0.0.1', '--port', '8000']
const child = spawn(python, args, { cwd: import.meta.dir, stdio: 'inherit' })
for (const signal of ['SIGINT', 'SIGTERM']) {
  process.once(signal, () => child.kill(signal))
}
child.once('exit', (code, signal) => {
  process.exitCode = code ?? (signal === 'SIGINT' ? 130 : 1)
})
