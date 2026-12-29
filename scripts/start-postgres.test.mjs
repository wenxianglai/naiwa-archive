import assert from 'node:assert/strict'
import test from 'node:test'
import { localPostgres } from './start-postgres.mjs'

const local = { NAIWA_DB_HOST: '127.0.0.1', NAIWA_PG_AUTOSTART: '1' }
const wsl = { ...local, WSL_INTEROP: '/run/WSL/test', NAIWA_WSL_WINDOWS_DB: '1' }

test('只有显式开启自动启动的 Windows 本机图库才改变 dev 的默认模式', () => {
  assert.equal(localPostgres({}, 'win32'), false)
  assert.equal(localPostgres({ ...local, NAIWA_PG_AUTOSTART: '0' }, 'win32'), false)
  assert.equal(localPostgres(local, 'win32'), true)
  assert.equal(localPostgres(local, 'linux'), false)
  assert.equal(localPostgres(local, 'darwin'), false)
})

test('WSL 需要显式选择 Windows 数据库，远程主机始终跳过', () => {
  assert.equal(localPostgres(wsl, 'linux'), true)
  assert.equal(localPostgres({ ...wsl, WSL_INTEROP: '' }, 'linux'), false)
  assert.equal(localPostgres({ ...wsl, NAIWA_WSL_WINDOWS_DB: '0' }, 'linux'), false)
  for (const platform of ['win32', 'linux']) {
    assert.equal(localPostgres({ ...wsl, NAIWA_DB_HOST: 'db.example' }, platform), false)
  }
})
