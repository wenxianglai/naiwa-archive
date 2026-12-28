import { spawn } from 'node:child_process'
import { once } from 'node:events'
import { mkdtempSync, rmdirSync } from 'node:fs'
import { createServer } from 'node:net'

// WSL 的 NAT 网络不能直连 Windows 回环地址。每条连接通过标准输入输出传输，
// 仅在当前用户的临时目录创建 PostgreSQL 套接字，不开放新的 TCP 端口。
export async function windowsPostgres() {
  const port = Number(process.env.NAIWA_DB_PORT || 5432)
  const node = Bun.which('node.exe')
  if (!node || !Number.isInteger(port) || port < 1 || port > 65535) {
    throw Error('请检查 Windows 的 node.exe 和 NAIWA_DB_PORT。')
  }
  const directory = mkdtempSync('/tmp/naiwa-pg-')
  const sockets = new Set()
  const server = createServer(socket => {
    const child = spawn(node, ['-e', `
      const db = require('node:net').connect(${port}, '127.0.0.1')
      process.stdin.pipe(db).pipe(process.stdout)
      db.on('error', error => {
        if (!process.stdin.readableEnded) console.error('Windows PostgreSQL:', error.message)
      })
      db.on('close', () => process.stdin.destroy())
    `], { stdio: ['pipe', 'pipe', 'inherit'] })
    sockets.add(socket)
    socket.on('close', () => {
      sockets.delete(socket)
      child.stdin.end()
      const timer = setTimeout(() => child.kill(), 1000)
      child.once('exit', () => clearTimeout(timer))
    })
    const close = () => socket.destroy()
    child.on('error', close)
    child.stdin.on('error', close)
    child.stdout.on('error', close)
    socket.on('error', close)
    socket.pipe(child.stdin)
    child.stdout.pipe(socket)
  })
  try {
    server.listen(directory + '/.s.PGSQL.' + port)
    await once(server, 'listening')
  } catch (error) {
    rmdirSync(directory)
    throw error
  }
  return {
    directory,
    async close() {
      for (const socket of sockets) socket.destroy()
      await new Promise(resolve => server.close(resolve))
      rmdirSync(directory)
    },
  }
}
