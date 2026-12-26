import assert from 'node:assert/strict';
import test from 'node:test';
import { searchIn } from '../src/data/search.ts';

const pictures = [
  { id: 1, name: '奶蛙', tags: ['经典'] },
  { id: 2, name: '晚安', tags: [] },
];

test('完整名称只有通用词时仍要筛选，空白才返回全部', () => {
  assert.deepEqual(searchIn(pictures, ' 奶蛙 ').found, [pictures[0]]);
  assert.deepEqual(searchIn(pictures, '  ').found, pictures);
});

test('编号查询保留标签条件', () => {
  assert.deepEqual(searchIn(pictures, '经典 2').found, []);
  assert.deepEqual(searchIn(pictures, '经典 1').found, [pictures[0]]);
});
