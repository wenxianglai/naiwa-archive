import assert from 'node:assert/strict'
import { test } from 'node:test'
import { readRecoveryText, recoveryText } from '../src/features/auth/recoveryText.ts'

const details = { userId: 12, code: 'NAIWA-test_Ab-C' }

test('备份标明用户 ID 和登录用户名，粘贴时兼容旧标签', () => {
  const account = { ...details, loginName: '小蛙_12' }
  const text = recoveryText(account)
  assert.match(text, /^用户 ID：12$/m)
  assert.match(text, /^登录用户名：小蛙_12$/m)
  assert.deepEqual(readRecoveryText(text), account)
  assert.deepEqual(readRecoveryText('奶蛙档案馆\n数字账号：12\n恢复码：NAIWA-test_Ab-C\n用户名：小蛙_12'), account)
})

test('粘贴整份备份时，用户 ID 和恢复码一起填入，密码不写入文件', () => {
  const text = recoveryText({ ...details, password: 'test-only-secret' })
  assert.ok(!text.includes('test-only-secret'))
  assert.deepEqual(readRecoveryText(text), details)
  assert.deepEqual(readRecoveryText('奶蛙档案馆\r\n用户 ID：12\r\n恢复码：NAIWA-test_Ab-C\r\n'), details)
})

test('单独的恢复码和不完整的备份不会覆盖其他输入框', () => {
  assert.equal(readRecoveryText(details.code), null)
  assert.equal(readRecoveryText('奶蛙档案馆\n数字账号：12'), null)
  assert.equal(readRecoveryText('奶蛙档案馆\n数字账号：0\n恢复码：NAIWA-test'), null)
})
