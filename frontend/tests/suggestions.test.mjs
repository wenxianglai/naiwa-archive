import assert from 'node:assert/strict';
import test from 'node:test';
import { act, useState } from 'react';
import { openPage } from './page.mjs';

test('修改输入后立即移除旧候选，退格可复用已缓存的提示', async (t) => {
  const page = await openPage(t);
  const { api } = await page.load('data/api.ts');
  const { useSuggestions } = await page.load('data/suggestions.ts');
  let run;
  window.setTimeout = (fn) => { run = fn; return 1; };
  window.clearTimeout = () => { run = undefined; };
  api.suggestions = async () => ({ data: ['经典萌图'] });
  let type;
  const words = await page.show(() => {
    const [value, setValue] = useState('经');
    type = setValue;
    return useSuggestions(value);
  });
  await act(async () => run());
  assert.deepEqual(words(), ['经典萌图']);
  await act(async () => type('经济'));
  assert.deepEqual(words(), []);
  await act(async () => type('经'));
  assert.deepEqual(words(), ['经典萌图']);
});
