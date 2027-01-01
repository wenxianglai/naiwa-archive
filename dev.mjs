// Run from the repository root via package.json. Keep the three services on loopback.
import { existsSync } from 'node:fs'
import { createServer } from 'node:net'
import { resolve } from 'node:path'
import { localPostgres } from './scripts/start-postgres.mjs'

const requested = process.argv[2] ?? 'dev'
const mode = requested === 'dev' && localPostgres() ? 'dev:real' : requested
let windowsDb
const host = '127.0.0.1'
const vite = resolve('frontend/node_modules/vite/bin/vite.js')
const wsl = process.platform === 'linux' && Boolean(process.env.WSL_INTEROP)
const node = (wsl && process.env.NAIWA_WSL_NODE) || 'node'
const venvPython = process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python'
const venv = resolve(venvPython)
const lightModels = process.env.NAIWA_LIGHT_MODELS
const children = new Set()
const modelPython = process.env.NAIWA_SEARCH_PYTHON || Bun.which('python') || 'python'
let stopping = false

function pythonCommand() {
  if (existsSync(venv)) return [venv]
  if (!Bun.which('uv')) throw Error('缺少 .venv 和 uv，请按 README 安装 Python 环境。')
  const requirements = mode === 'test' ? 'requirements-dev.txt' : 'requirements.txt'
  const uv = ['uv', 'run', '--python', '3.11', '--with-requirements', resolve('backend', requirements)]
  if (Bun.spawnSync([...uv, '--offline', 'python', '-V']).success) uv.push('--offline')
  return [...uv, 'python']
}

function demoSearchCommand() {
  if (!lightModels || process.env.NAIWA_SEARCH_PYTHON) return [modelPython]
  const lightPython = resolve(lightModels, venvPython)
  return existsSync(lightPython) ? [lightPython] : pythonCommand()
}

function start(command, cwd, extra = {}) {
  if (stopping) throw Error('已取消启动')
  const child = Bun.spawn(command, {
    cwd, stdio: ['inherit', 'inherit', 'inherit'],
    env: { ...process.env, BUN_FEATURE_FLAG_NO_ORPHANS: '0', ...extra },
  })
  children.add(child)
  child.exited.then(() => children.delete(child))
  return child
}

const python = (...args) => start([...pythonCommand(), '-m', ...args], 'backend',
  mode === 'test' ? { NAIWA_TEST_POSTGRES: '0' } : {
    NAIWA_DEV_PYTHON: modelPython,
    ...(windowsDb && { NAIWA_DB_HOST: windowsDb.directory }),
  })

async function stop() {
  if (stopping) return
  stopping = true
  const running = [...children]
  for (const child of running) child.kill('SIGTERM')
  const timer = setTimeout(() => {
    for (const child of children) child.kill('SIGKILL')
  }, 5000)
  await Promise.all(running.map(child => child.exited))
  clearTimeout(timer)
}

function checkPort(port) {
  return new Promise((ok, fail) => {
    const probe = createServer()
    probe.once('error', error => fail(Error(
      host + ':' + port + ' 无法使用 (' + error.code + ')。请先关闭占用端口的服务。')))
    probe.listen(port, host, () => probe.close(ok))
  })
}

async function ready(services) {
  const pending = new Map(services)
  const deadline = Date.now() + 60000
  while (!stopping && pending.size) {
    if (Date.now() > deadline) throw Error('等待服务超时，请检查 ' + [...pending.keys()].join(', '))
    for (const [port, path] of pending) {
      try {
        const res = await fetch('http://' + host + ':' + port + path, {
          signal: AbortSignal.timeout(1000), redirect: 'error',
        })
        await res.body?.cancel()
        if (res.ok) pending.delete(port)
      } catch { /* Still starting. Child exit is handled separately. */ }
    }
    if (pending.size) await Bun.sleep(120)
  }
}

async function serve() {
  const demo = mode === 'dev:demo'
  const mock = mode === 'dev:mock'
  const data = demo ? 'demo' : mock ? 'mock' : 'real'
  const label = demo ? '示例图库' : mock ? 'Mock' : 'PostgreSQL'
  const withAdmin = mode === 'admin' || mode === 'dev:all'
  const withWeb = mode !== 'admin'
  if (withWeb) checkFrontend()
  const urls = new Map()
  if (withWeb) {
    urls.set(8000, '/openapi.json')
    urls.set(5173, '/')
  }
  if (withAdmin) urls.set(8765, '/')
  await Promise.all([...urls.keys()].map(checkPort))
  const models = resolve(lightModels || process.env.NAIWA_SEARCH_MODELS || '.naiwa-search')
  if (demo && !process.env.NAIWA_SEARCH_URL && (lightModels || existsSync(resolve(models, 'review/demo.json')))) {
    try {
      const build = start([...demoSearchCommand(), '-X', 'utf8', 'backend/scripts/search_index.py', '--models', models,
        '--compile', '--if-changed'], '.')
      if (await build.exited !== 0) console.warn('搜索索引更新失败，继续启动示例图库。')
    } catch (error) {
      console.warn('无法更新搜索索引', error.message)
    }
    if (stopping) return
  }
  if (!demo && !mock) {
    console.log('【真实图库】PostgreSQL · 修改会永久保存')
    if (await python('scripts.db_status').exited !== 0) {
      throw Error('请检查 PostgreSQL 和 .env。只想体验网站可运行 bun run dev:demo。需要升级时先运行 bun run db:backup，再运行 bun run db:migrate。')
    }
    if (withWeb && !process.env.NAIWA_SEARCH_URL &&
        (lightModels || process.env.NAIWA_SEARCH_MODELS || existsSync('.naiwa-search/review/search_index.json'))) {
      console.log('正在检查图库搜索索引，首次构建可能需要几分钟。')
      if (await python('scripts.search_index', '--real', '--compile', '--if-changed').exited !== 0) {
        console.warn('无法更新图库搜索索引，继续启动并保留普通搜索。')
      }
      if (stopping) return
    }
    if (withWeb && existsSync('inbox/.similar.db') && existsSync('../naiwa-yolo-model/model/similar.pt')) {
      if (await python('scripts.explore_neighbors').exited !== 0) {
        console.warn('探索页相似图片索引更新失败，继续使用上次生成的索引。')
      }
      if (stopping) return
    }
    if (withAdmin && await start(['bun', 'run', 'build:admin'], 'frontend').exited !== 0) {
      throw Error('管理后台构建失败')
    }
  } else console.log('【' + label + '】临时图库 · 重启后还原')

  const services = []
  if (withWeb) {
    const app = demo ? ['library:create_demo_app', '--factory', '--app-dir', resolve('frontend/demo')]
      : mock ? ['app.mock:create_mock_app', '--factory'] : ['app.main:app']
    services.push(['API', python('uvicorn', ...app, '--no-proxy-headers', '--host', host, '--port', '8000', '--timeout-keep-alive', '35')])
    services.push(['Frontend', start([node, vite, '--host', host, '--port', '5173', '--strictPort', ...(demo ? ['--mode', 'demo'] : [])],
      'frontend', { VITE_NAIWA_DATA: data })])
  }
  if (withAdmin) services.push(['Local Admin', python('admin')])
  const exited = Promise.race(services.map(async ([name, child]) => {
    const code = await child.exited
    if (!stopping) throw Error(name + ' 意外退出 (' + code + ')，正在关闭本次启动的其他服务。')
  }))
  await Promise.race([ready(urls), exited])
  if (stopping) return
  console.log('\n' + label + ' 已就绪 · Ctrl+C 一起关闭')
  if (withWeb) console.log('Frontend    http://127.0.0.1:5173/\nSwagger UI  http://127.0.0.1:8000/docs')
  if (withAdmin) console.log('Local Admin http://127.0.0.1:8765/')
  await exited
}

function checkFrontend() {
  if (!existsSync(vite)) throw Error('缺少 frontend/node_modules/vite/bin/vite.js。请按 README 的“安装依赖”恢复前端依赖。')
}

async function main() {
  if (wsl && process.env.NAIWA_WSL_WINDOWS_DB === '1' &&
      (process.env.NAIWA_DB_HOST || host) === host &&
      ['dev', 'dev:real', 'dev:all', 'admin', 'db:status', 'db:schema', 'db:schema:export', 'migration:package'].includes(mode)) {
    const { windowsPostgres } = await import('./scripts/wsl-postgres.mjs')
    windowsDb = await windowsPostgres()
    console.log('通过 WSL 连接 Windows 本机 PostgreSQL')
  }
  const args = process.argv.slice(3)
  if (args[0] === '--') args.shift()
  switch (mode) {
    case 'search:debug': return python('scripts.search_debug', ...args).exited
    case 'storage:check': return python('scripts.storage_check', ...args).exited
    case 'migration:restore': case 'migration:verify':
      return python('scripts.restore_drill', mode.split(':')[1], ...args).exited
    case 'migration:package': return python('scripts.migration_package', ...args).exited
    case 'migration:preflight': return python('scripts.migration_preflight', ...args).exited
    case 'migration:verify-import': case 'migration:rollback':
      return python('scripts.migration_batch', mode.split(':')[1], ...args).exited
    case 'migration:validate': case 'migration:dry-run': case 'migration:apply':
      return python('scripts.migration_import', mode.split(':')[1], ...args).exited
    case 'migration:export': case 'migration:preview':
      return python('scripts.migration', mode.split(':')[1], ...args).exited
    case 'backup:preview': case 'backup:inbox': case 'backup:full': case 'backup:list':
      return python('scripts.backup', mode.split(':')[1], ...args).exited
    case 'backup:verify': {
      // Python runs in backend/. Resolve paths typed in the repo root before changing cwd.
      const paths = args.map(arg => arg.startsWith('-') ? arg : resolve(arg))
      return python('scripts.backup', 'verify', ...paths).exited
    }
    case 'db:schema': case 'db:schema:export': case 'db:schema:compare': {
      const action = mode.split(':')[2] ?? 'show'
      const paths = args.map(arg => arg.startsWith('--output=') ? '--output=' + resolve(arg.slice(9))
        : arg.startsWith('-') ? arg : resolve(arg))
      return python('scripts.schema_audit', action, ...paths).exited
    }
    case 'db:status': return python('scripts.db_status').exited
    case 'db:backup': return python('scripts.backup', 'create').exited
    case 'db:migrate': return python('alembic', 'upgrade', 'head').exited
    case 'duplicates:check': case 'duplicates:scan': case 'duplicates:report': {
      const options = process.argv.slice(3)
      if (options[0] === '--') options.shift()
      return python('scripts.duplicates', mode.split(':')[1], ...options).exited
    }
    case 'test': {
      const code = await python('pytest', '-q').exited
      if (code || stopping) return code
      checkFrontend()
      return start([node, 'node_modules/typescript/bin/tsc', '--noEmit'], 'frontend').exited
    }
    case 'dev': case 'dev:demo': case 'dev:mock': case 'dev:real': case 'dev:all': case 'admin':
      await serve()
      return 0
    default: throw Error('未知命令 ' + mode)
  }
}

let shutdown
function shutdownAll() {
  return shutdown ??= stop()
}
process.on('SIGINT', shutdownAll)
process.on('SIGTERM', shutdownAll)
try {
  process.exitCode = await main()
} catch (error) {
  if (!stopping) {
    console.error(error.message)
    process.exitCode = 1
  }
} finally {
  await shutdownAll()
  await windowsDb?.close()
}
