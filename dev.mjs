// bun run dev：同时启动前端（5173）和后端（8000），一起结束。
// 没有用 bun run --parallel，因为它在 Windows 上不响应 Ctrl+C（oven-sh/bun#42962）。
const frontend = Bun.serve({
  hostname: '127.0.0.1',
  port: 5173,
  routes: { '/*': { dir: 'frontend' } },
})
console.log(`前端 ${frontend.url}`)

const uv = ['uv', 'run', '--python', '3.11', '--with-requirements', 'backend/requirements.txt']
// 依赖都已缓存时不联网，断网也能启动。
if (Bun.spawnSync([...uv, '--offline', 'python', '-V']).success) uv.push('--offline')

const backend = Bun.spawn([
  ...uv, 'python', '-m', 'uvicorn', 'app.mock:create_mock_app', '--factory', '--app-dir', 'backend', '--host', '127.0.0.1', '--port', '8000',
], { stdio: ['inherit', 'inherit', 'inherit'] })

// 后端也会收到 Ctrl+C，给它 3 秒收尾，之后由 --no-orphans 强制结束。
process.on('SIGINT', () => setTimeout(() => process.exit(), 3000))
process.exit(await backend.exited)
