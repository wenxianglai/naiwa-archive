import assert from 'node:assert/strict';
import test from 'node:test';
import { planSearch, searchIn } from '../src/data/search.ts';

test('截断长查询时保留完整的扩展汉字', () => {
  const query = '图'.repeat(79) + '𠮷';
  assert.equal(planSearch(query + '野', { tags: [], series: [] })[0].search.q, query);
});

const pictures = [
  { id: 1, name: '奶蛙', tags: ['经典'] },
  { id: 2, name: '晚安', tags: [] },
];

test('输入预览不发起推理，同一段话提交后再问模型', () => {
  const names = { tags: [], series: [] };
  const phrase = '我快要气死了';
  assert.deepEqual(planSearch(phrase, names, false)[0].search, { q: phrase });
  assert.deepEqual(planSearch(phrase, names, true)[0].search, { q: phrase, ask: phrase });
});

test('只有首次非编号搜索询问模型，后续步骤仍按编号或标签筛选', () => {
  const names = { tags: [{ name: '经典' }], series: [] };
  const queries = (text) => planSearch(text, names).map(({ search }) => search);
  assert.deepEqual(queries('经典 2'), [{ q: '经典 2', ask: '经典 2' }, { tag: ['经典'], q: '2' }]);
  assert.deepEqual(queries('第 2 号'), [{ q: '第 2 号' }, { q: '2' }]);
  assert.deepEqual(queries('奶蛙'), [{ q: '奶蛙', ask: '奶蛙' }]);
  assert.deepEqual(queries('  '), [{}]);
});

test('完整名称只有通用词时仍要筛选，空白才返回全部', () => {
  assert.deepEqual(searchIn(pictures, ' 奶蛙 ').found, [pictures[0]]);
  assert.deepEqual(searchIn(pictures, '  ').found, pictures);
});

test('编号查询保留标签条件', () => {
  assert.deepEqual(searchIn(pictures, '经典 2').found, []);
  assert.deepEqual(searchIn(pictures, '经典 1').found, [pictures[0]]);
});
