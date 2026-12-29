import assert from 'node:assert/strict'
import { test } from 'node:test'
import { passwordStrength } from '../src/features/auth/passwordStrength.ts'
import { checkLoginName, checkNewPassword, newPasswordHint, parseLogin } from '../src/features/auth/authValidation.ts'

test('设置新密码时按字符计数，保留首尾空格', () => {
  assert.ok(checkNewPassword('🐸'.repeat(5)))
  assert.equal(checkNewPassword(' ' + '🐸'.repeat(4) + ' '), '')
  assert.equal(checkNewPassword('🐸'.repeat(128)), '')
  assert.ok(checkNewPassword('🐸'.repeat(129)))
})

test('新密码提示按字符数显示还差几个或需要删几个', () => {
  assert.equal(newPasswordHint(''), '密码要有 6 到 128 个字符')
  assert.equal(newPasswordHint('🐸'.repeat(5)), '再输入 1 个字符')
  assert.equal(newPasswordHint(' ' + '🐸'.repeat(4) + ' '), '密码长度符合要求')
  assert.equal(newPasswordHint('🐸'.repeat(128)), '密码长度符合要求')
  assert.equal(newPasswordHint('🐸'.repeat(130)), '请删掉 2 个字符')
})

test('密码强度在新长度范围内仍按字符种类分级', () => {
  assert.equal(passwordStrength('abcdef').level, 1)
  assert.equal(passwordStrength('abc123').level, 2)
  assert.equal(passwordStrength('Abc123').level, 3)
  assert.equal(passwordStrength('Abc123'.repeat(22).slice(0, 131)).tip, '请删掉 3 个字符')
})

test('用户 ID 支持直接输入数字和复制带昵称的账号', () => {
  for (const account of ['12', '小蛙#12', ' 小蛙＃１２ ']) {
    assert.equal(parseLogin(account), 12)
  }
  assert.equal(parseLogin(' '), null)
  assert.equal(parseLogin('0'), null)
})

test('登录用户名允许中英文，纯数字用于识别用户 ID', () => {
  for (const name of ['小蛙', 'Frog_12', '𠮷'.repeat(20), '2〇', '蛙\u{33479}']) {
    assert.equal(checkLoginName(name), '')
    assert.equal(parseLogin(' ' + name + ' '), name)
  }
  for (const name of [' ', 'A', '1234', '_2_', 'A'.repeat(21), '小 蛙', '🐸🐸', '小蛙#12']) {
    assert.ok(checkLoginName(name))
  }
})
