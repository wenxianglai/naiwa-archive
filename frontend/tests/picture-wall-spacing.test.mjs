import assert from 'node:assert/strict'
import { test } from 'node:test'
import { arrangeWall } from '../src/components/pictureWallLayout.ts'
import { spacePage, spaceWall } from '../src/components/pictureWallSpacing.ts'

const columns = { count: 2, width: 100, gap: 10 }
const card = (id, height = 100, near = []) => ({ id, height, width: 100, near: new Set(near) })
const ids = items => items.map(p => p.id)

function neighbors(items, cols, alignBottom) {
  const { places } = arrangeWall(items, cols, { count: 0, ids: [], columns: [] }, alignBottom)
  const pairs = []
  for (const [i, a] of places.entries()) {
    for (let j = 0; j < i; j++) {
      const b = places[j]
      if (!items[i].near.has(items[j].id) && !items[j].near.has(items[i].id)) continue
      const vertical = a.column === b.column && a.top === b.top + b.height + cols.gap
      const horizontal = Math.abs(a.column - b.column) === 1 &&
        Math.max(a.top, b.top) < Math.min(a.top + a.height, b.top + b.height)
      if (vertical || horizontal) pairs.push([items[j].id, items[i].id])
    }
  }
  return pairs
}

test('长图与另一列的第三张短图重叠，追加时只调整新图', () => {
  const previous = [card(1, 300, [4]), card(2), card(3)]
  const page = [card(4), card(5), card(6)]
  assert.deepEqual(neighbors([...previous, ...page], columns, false), [[1, 4]])
  const result = spacePage(previous, page, columns, false)
  assert.deepEqual(neighbors([...previous, ...result], columns, false), [])
  assert.deepEqual(ids(previous), [1, 2, 3])
  assert.deepEqual(ids(page), [4, 5, 6])
  assert.deepEqual(ids(result).sort(), [4, 5, 6])
})

test('只在末页拉平后相邻的图片也要分开', () => {
  const page = [220, 100, 100, 100, 80, 180, 280, 40].map((h, i) => card(i, h))
  page[3].near.add(0)
  assert.deepEqual(neighbors(page, columns, false), [])
  assert.deepEqual(neighbors(page, columns, true), [[0, 3]])
  assert.deepEqual(spacePage([], page, columns, false), page)
  assert.deepEqual(neighbors(spacePage([], page, columns, true), columns, true), [])
})

test('密集相似组在两列和七列都能分散，重复排版保持顺序', () => {
  const group = Array.from({ length: 12 }, (_, i) => i)
  const page = Array.from({ length: 40 }, (_, i) => card(i, 100, i < group.length ? group : []))
  for (const count of [2, 7]) {
    const cols = { ...columns, count }
    const result = spacePage([], page, cols, false)
    assert.ok(neighbors(page, cols, false).length > 0)
    assert.deepEqual(neighbors(result, cols, false), [])
    assert.deepEqual(ids(result).sort((a, b) => a - b), ids(page))
    assert.deepEqual(ids(spacePage([], page, cols, false)), ids(result))
  }
})

test('只有对角相似、没有相似数据或全部相似时保留原序', () => {
  const page = [card(1), card(2), card(3), card(4)]
  assert.deepEqual(spacePage([], page, columns, false), page)
  page[0].near.add(4)
  assert.deepEqual(spacePage([], page, columns, false), page)
  for (const item of page) item.near = new Set(ids(page))
  assert.deepEqual(spacePage([], page, columns, false), page)
})

test('探索页单向编号表能处理跨页相邻，追加与整批恢复一致', () => {
  const input = Array.from({ length: 84 }, (_, i) => card(i))
  const pairs = new Map([[1, new Set([0])], [40, new Set([38])], [81, new Set([80])]])
  const first = spaceWall(input.slice(0, 40), columns, pairs, 40, false)
  const next = spaceWall(input.slice(0, 80), columns, pairs, 40, false, first)
  const full = spaceWall(input, columns, pairs, 40, true, next)
  assert.equal(next.items[0], first.items[0])
  assert.equal(full.items[40], next.items[40])
  assert.notEqual(full.items[40].id, 40)
  assert.deepEqual(neighbors(full.items, columns, true), [])
  assert.deepEqual(full, spaceWall(input, columns, pairs, 40, true))
  assert.equal(spaceWall(input, columns, pairs, 40, true, full), full)
  for (const [i, item] of full.items.entries()) {
    assert.equal(input[item.index].id, item.id)
    assert.equal(Math.floor(item.index / 40), Math.floor(i / 40))
  }
})

test('切换列数或替换同位置图片后重新排版', () => {
  const input = Array.from({ length: 40 }, (_, i) => card(i))
  const pairs = new Map([[5, new Set([0])]])
  const mobile = spaceWall(input, columns, pairs, 40, false)
  assert.deepEqual(ids(mobile.items), ids(input))
  const wide = { ...columns, count: 5 }
  const desktop = spaceWall(input, wide, pairs, 40, false, mobile)
  assert.notDeepEqual(ids(desktop.items), ids(input))
  assert.deepEqual(neighbors(desktop.items, wide, false), [])
  const updated = [card(100), ...input.slice(1)]
  assert.deepEqual(ids(spaceWall(updated, wide, pairs, 40, false, desktop).items), ids(updated))
})
