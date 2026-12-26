import assert from 'node:assert/strict'
import { test } from 'node:test'
import { searchIn } from '../src/data/search.ts'
import { checkNickname } from '../src/features/auth/authValidation.ts'

test('在点赞记录里按编号和标签查找，要同时匹配全部条件', () => {
  const pictures = [
    { id: 1, tags: ['经典', '快乐'], series: null },
    { id: 2, tags: ['快乐'], series: null },
  ]
  const ids = (text) => searchIn(pictures, text).found.map(({ id }) => id)
  assert.deepEqual(ids('经典 2'), [])
  assert.deepEqual(ids('经典 快乐 2'), [])
  assert.deepEqual(ids('经典 1'), [1])
  assert.deepEqual(ids('快乐 2'), [2])
  assert.deepEqual(ids('2'), [2])
})

test('昵称按 Unicode 码点计数，允许扩展汉字、〇、英文字母、数字和下划线', () => {
  for (const text of ['二〇二六', '𠮷野', '𠮷'.repeat(20), 'aZ_9']) {
    assert.equal(checkNickname(text), '', text)
  }
  for (const text of ['𠮷', '𠮷'.repeat(21), '小 蛙', '小🐸', '蛙é', '蛙Ａ']) {
    assert.notEqual(checkNickname(text), '', text)
  }
})
