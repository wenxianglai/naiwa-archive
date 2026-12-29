import { spawn, spawnSync } from 'node:child_process'
import { once } from 'node:events'
import { closeSync, openSync, readFileSync } from 'node:fs'
import { join } from 'node:path'
import { setTimeout as sleep } from 'node:timers/promises'

export function localPostgres(env = process.env, platform = process.platform) {
  if (env.NAIWA_PG_AUTOSTART !== '1' || env.NAIWA_DB_HOST !== '127.0.0.1') return false
  return platform === 'win32' ||
    (platform === 'linux' && Boolean(env.WSL_INTEROP) && env.NAIWA_WSL_WINDOWS_DB === '1')
}

// 在 --no-orphans 管理的开发服务之前启动，退出网站时保留数据库。
async function startLocal(port) {
  const data = 'storage/pg-local/data'
  const version = readFileSync(join(data, 'PG_VERSION'), 'utf8').trim()
  if (!/^\d+$/.test(version)) throw Error('无法识别本机 PostgreSQL 版本。')
  const bin = join(process.env.ProgramFiles, 'PostgreSQL', version, 'bin')
  function run(tool, ...args) {
    const result = spawnSync(join(bin, tool + '.exe'), ['-D', data, ...args], { encoding: 'utf8' })
    if (result.error) throw result.error
    return result
  }
  function setting(name) {
    const result = run('postgres', '-C', name)
    if (result.status !== 0) throw Error('无法读取数据库配置。' + result.stderr.trim())
    return result.stdout.trim()
  }
  if (setting('port') !== port || setting('listen_addresses') !== '127.0.0.1') {
    throw Error('本机 PostgreSQL 的地址或端口与图库配置不符，已取消自动启动。')
  }
  const status = run('pg_ctl', 'status')
  if (status.status === 0) return
  if (status.status !== 3) throw Error('无法检查本机 PostgreSQL 状态。' + status.stderr.trim())

  console.log('正在启动本机 PostgreSQL 127.0.0.1:' + port)
  // 让数据库脱离终端的 Ctrl+C，且不继承会阻塞启动脚本退出的输出管道。
  // Windows 下 pg_ctl 和 postgres 不能同时重定向到同一文件。
  const fd = openSync('storage/pg-local/startup.log', 'a')
  try {
    for (let attempt = 0; attempt < 2; attempt++) {
      const child = spawn(join(bin, 'pg_ctl.exe'), [
        '-D', data, '-l', 'storage/pg-local/server.log', '-w', 'start',
      ], { detached: true, windowsHide: true, stdio: ['ignore', fd, fd] })
      const [code] = await once(child, 'exit')
      if (code === 0) return
      // 刚停库时 Windows 可能还没释放日志文件。确认仍处于停机状态再重试一次。
      if (attempt === 0) {
        await sleep(2000)
        if (run('pg_ctl', 'status').status !== 3) break
      }
    }
    throw Error('请查看 storage/pg-local 下的 startup.log 和 server.log。')
  } finally {
    closeSync(fd)
  }
}

function main() {
  const env = process.env
  // Windows 和 WSL 都用 Windows Node 启动独立进程，只传端口。
  if (process.platform === 'win32' && process.argv[2] === '--windows') return startLocal(process.argv[3])
  if (!localPostgres()) return
  const result = spawnSync('node.exe', ['scripts/start-postgres.mjs', '--windows', env.NAIWA_DB_PORT || '5432'], { stdio: 'inherit' })
  if (result.error) throw result.error
  process.exitCode = result.status ?? 1
}

try {
  if (import.meta.main) await main()
} catch (error) {
  console.error('自动启动 PostgreSQL 失败。' + error.message)
  process.exitCode = 1
}
