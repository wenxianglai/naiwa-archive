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

test('冷启动未满一页时无解就等待，更多图片就绪后再排，不遗漏图片', () => {
  const input = [card(1), card(2), card(3), card(4)]
  const pairs = new Map([[1, new Set([2])]])
  const early = spaceWall(input.slice(0, 2), columns, pairs, 4, false)
  assert.deepEqual(early.items, [])
  const page = spaceWall(input, columns, pairs, 4, false, early)
  assert.deepEqual(neighbors(page.items, columns, false), [])
  assert.deepEqual(ids(page.items).sort(), [1, 2, 3, 4])
})

test('冷启动未满一页时，旧相似关系不能阻止显示已换成 GIF 的图片', () => {
  const input = [card(1), card(2)]
  const pairs = new Map([[2, new Set([1])]])
  const waiting = spaceWall(input, columns, pairs, 4, false)
  assert.deepEqual(waiting.items, [])
  const mixed = [{ ...input[0], record: { media_type: 'gif' } }, input[1]]
  assert.deepEqual(ids(spaceWall(mixed, columns, pairs, 4, false, waiting).items), [1, 2])
})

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

test('末页拉平能分开的相似图可以在原始布局中左右重叠', () => {
  const cols = { count: 2, width: 173, gap: 12 }
  const input = [160, 160, 100, 250].map((h, i) => card(i + 1, h))
  const pairs = new Map([[1, new Set([2])], [3, new Set([4])]])
  const { items } = spaceWall(input, cols, pairs, 40, true)
  assert.deepEqual(neighbors(items, cols, true), [])
  assert.deepEqual(ids(items).sort(), [1, 2, 3, 4])
})

test('前页无法分开的相似图不妨碍末页重排', () => {
  const input = Array.from({ length: 44 }, (_, i) => card(i + 1))
  const group = ids(input.slice(0, 40))
  const pairs = new Map(group.map(id => [id, new Set(group)]))
  pairs.set(41, new Set([42]))
  const first = spaceWall(input.slice(0, 40), columns, pairs, 40, false)
  const { items } = spaceWall(input, columns, pairs, 40, true, first)
  assert.deepEqual(ids(items.slice(0, 40)), group)
  assert.deepEqual(neighbors(items, columns, true).filter(([a, b]) => a > 40 || b > 40), [])
  assert.deepEqual(ids(items.slice(40)).sort(), [41, 42, 43, 44])
})

test('末页拉平后仍要检查前页新增的重叠和跨页重叠', () => {
  for (const [heights, a, b] of [
    [[100, 100, 100, 100, 100, 160], 0, 3],
    [[100, 160, 100, 160, 100, 160], 1, 4],
  ]) {
    const input = heights.map((height, i) => card(i, height))
    input[a].near.add(b)
    assert.deepEqual(neighbors(input, columns, false), [])
    assert.deepEqual(neighbors(input, columns, true), [[a, b]])
    const previous = input.slice(0, 4)
    const result = spacePage(previous, input.slice(4), columns, true)
    assert.deepEqual(neighbors([...previous, ...result], columns, true), [])
  }
})

test('末页试排保留前页两列的高度差和小数间距下的原始顺序', () => {
  for (const [gap, heights, a, b, expected] of [
    [10, [150, 60, 60, 60, 60, 150, 150, 150, 60, 100, 60, 150, 100, 100, 150, 100, 150, 150], 17, 15, [17, 16]],
    [0.3, [60, 150, 100, 60, 100, 100, 100, 150, 150, 100, 150, 60, 60, 60, 100, 60, 150, 100, 150], 14, 10, [16, 18, 17]],
  ]) {
    const items = heights.map((height, id) => card(id, height))
    items[a].near.add(b)
    const result = spacePage(items.slice(0, 16), items.slice(16), { ...columns, gap }, true)
    assert.deepEqual(ids(result), expected)
  }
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

test('同编号和尺寸换成 GIF 时，单向相似关系的两端都不再参与排版', () => {
  const input = [card(1), card(2), card(3), card(4)]
  const pairs = new Map([[1, new Set([2])]])
  const previous = spaceWall(input, columns, pairs, 40, true)
  assert.deepEqual(ids(previous.items), [1, 3, 4, 2])
  for (const id of [1, 2]) {
    const changed = input.map(item => item.id === id
      ? { ...item, record: { media_type: 'gif', animated: false } } : item)
    const fresh = spaceWall(changed, columns, pairs, 40, true, previous)
    assert.deepEqual(ids(fresh.items), ids(input))
    assert.equal(spaceWall(changed, columns, pairs, 40, true, fresh), fresh)
    assert.deepEqual(ids(spaceWall(input, columns, pairs, 40, true, fresh).items), ids(previous.items))
  }
})

test('纯 GIF 列表无需读取相似图编号表', () => {
  const input = [1, 2, 3, 4].map(id => ({ ...card(id), record: { media_type: 'gif' } }))
  const pairs = { get() { assert.fail('GIF 不应查询相似图') } }
  assert.deepEqual(ids(spaceWall(input, columns, pairs, 40, true).items), ids(input))
})
