import assert from 'node:assert/strict'
import { test } from 'node:test'
import { arrangeWall, TAIL_CARDS } from '../src/components/pictureWallLayout.ts'

const EMPTY_PLACED = { count: 0, ids: [], columns: [] }

test('多列同高时优先选最左侧的最短列，翻页后顺序不变', () => {
  const items = [220, 100, 100, 100, 100, 100].map((height, id) => ({ id, height, width: 100 }))
  const columns = { count: 3, width: 100, gap: 10 }
  const first = arrangeWall(items.slice(0, 3), columns, EMPTY_PLACED, false)
  const next = arrangeWall(items, columns, first.placed, false)
  assert.deepEqual(next.placed.columns, [0, 1, 2, 1, 2, 1])
  assert.deepEqual(next, arrangeWall(items, columns, EMPTY_PLACED, false))
})

function makeItems(count, seed = 1) {
  const ratios = [
    [600, 600],
    [600, 800],
    [800, 600],
    [500, 900],
    [900, 520],
    [640, 720],
    [700, 700],
    [520, 780],
  ]
  return Array.from({ length: count }, (_, i) => {
    const [width, height] = ratios[(i * 3 + seed) % ratios.length]
    return { id: i + 1, width, height }
  })
}

function assertColumnsAligned(result, colCount, gap) {
  const perCol = Array.from({ length: colCount }, () => [])
  for (const place of result.places) {
    perCol[place.column].push(place)
  }
  const nonEmpty = perCol.filter((col) => col.length > 0)
  assert.ok(nonEmpty.length > 0)
  for (const col of nonEmpty) {
    for (let i = 1; i < col.length; i++) {
      assert.equal(col[i].top, col[i - 1].top + col[i - 1].height + gap, '相邻图片间距应严格等于 gap')
    }
    const last = col.at(-1)
    assert.equal(last.top + last.height, result.height, '每列末尾都应严格齐平到容器底边')
  }
}

test('到达列表末尾时，2/3/4/5 列在混合比例与极端比例下都严格水平齐平', () => {
  const gap = 16
  for (const count of [2, 3, 4, 5]) {
    for (const total of [5, 15, 40]) {
      const items = makeItems(total, count)
      const result = arrangeWall(items, { count, width: 280, gap }, EMPTY_PLACED, true)
      assertColumnsAligned(result, count, gap)
    }

    const extreme = [
      ...makeItems(6, 2),
      { id: 100, width: 400, height: 1100 },
      { id: 101, width: 1000, height: 350 },
    ]
    const extremeResult = arrangeWall(extreme, { count, width: 260, gap }, EMPTY_PLACED, true)
    assertColumnsAligned(extremeResult, count, gap)
  }
})

test('分页加载中（alignBottom = false）保持原始比例高度不做拉平', () => {
  const items = makeItems(25, 3)
  const width = 280
  const gap = 16
  const result = arrangeWall(items, { count: 4, width, gap }, EMPTY_PLACED, false)
  result.places.forEach((place, i) => {
    const expected = Math.round((width * items[i].height) / items[i].width)
    assert.equal(place.height, expected)
  })
})

test('长列表拉平只微调每列底部最多 TAIL_CARDS 张，上方图片位置与高度完全不变', () => {
  const items = makeItems(120, 5)
  const cols = { count: 4, width: 280, gap: 16 }
  const raw = arrangeWall(items, cols, EMPTY_PLACED, false)
  const aligned = arrangeWall(items, cols, EMPTY_PLACED, true)
  assertColumnsAligned(aligned, cols.count, cols.gap)

  const perCol = Array.from({ length: cols.count }, () => [])
  raw.places.forEach((place, i) => perCol[place.column].push(i))

  for (const indices of perCol) {
    const untouched = indices.slice(0, Math.max(0, indices.length - TAIL_CARDS))
    assert.ok(untouched.length > 0)
    for (const idx of untouched) {
      assert.deepEqual(aligned.places[idx], raw.places[idx])
    }
  }
})

test('边界情况：空列表、单列、少于列数、保留已有列归属', () => {
  const gap = 16
  const empty = arrangeWall([], { count: 4, width: 280, gap }, EMPTY_PLACED, true)
  assert.equal(empty.height, 0)
  assert.equal(empty.places.length, 0)

  const items = makeItems(6, 1)
  const single = arrangeWall(items, { count: 1, width: 350, gap }, EMPTY_PLACED, true)
  assertColumnsAligned(single, 1, gap)

  const two = [
    { id: 1, width: 400, height: 600 },
    { id: 2, width: 600, height: 400 },
  ]
  const sparse = arrangeWall(two, { count: 4, width: 260, gap }, EMPTY_PLACED, true)
  assertColumnsAligned(sparse, 4, gap)

  const first = arrangeWall(items, { count: 3, width: 280, gap }, EMPTY_PLACED, false)
  const extended = [...items, { id: 7, width: 500, height: 700 }]
  const next = arrangeWall(extended, { count: 3, width: 280, gap }, first.placed, true)
  assertColumnsAligned(next, 3, gap)
  for (let i = 0; i < items.length; i++) {
    assert.equal(next.places[i].column, first.places[i].column)
  }
})
