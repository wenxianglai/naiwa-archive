import assert from 'node:assert/strict'
import { test } from 'node:test'
import { checkLoginName, checkNewPassword, newPasswordHint, parseLogin } from '../src/features/auth/authValidation.ts'

test('设置新密码时按字符计数，保留首尾空格', () => {
  assert.ok(checkNewPassword('🐸'.repeat(14)))
  assert.equal(checkNewPassword(' ' + '🐸'.repeat(13) + ' '), '')
  assert.equal(checkNewPassword('🐸'.repeat(128)), '')
  assert.ok(checkNewPassword('🐸'.repeat(129)))
})

test('新密码提示按字符数显示还差几个或需要删几个', () => {
  assert.equal(newPasswordHint(''), '至少 15 个字符，可以用一句话')
  assert.equal(newPasswordHint('🐸'.repeat(14)), '再输入 1 个字符')
  assert.equal(newPasswordHint(' ' + '🐸'.repeat(13) + ' '), '密码长度符合要求')
  assert.equal(newPasswordHint('🐸'.repeat(128)), '密码长度符合要求')
  assert.equal(newPasswordHint('🐸'.repeat(130)), '请删掉 2 个字符')
})

test('数字账号支持直接输入数字和复制带昵称的账号', () => {
  for (const account of ['12', '小蛙#12', ' 小蛙＃１２ ']) {
    assert.equal(parseLogin(account), 12)
  }
  assert.equal(parseLogin(' '), null)
  assert.equal(parseLogin('0'), null)
})

test('登录用户名允许中英文，数字账号保留给旧用户', () => {
  for (const name of ['小蛙', 'Frog_12', '𠮷'.repeat(20), '2〇', '蛙\u{33479}']) {
    assert.equal(checkLoginName(name), '')
    assert.equal(parseLogin(' ' + name + ' '), name)
  }
  for (const name of [' ', 'A', '1234', '_2_', 'A'.repeat(21), '小 蛙', '🐸🐸', '小蛙#12']) {
    assert.ok(checkLoginName(name))
  }
})
