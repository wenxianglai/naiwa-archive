import assert from 'node:assert/strict';
import test from 'node:test';
import { act, useState } from 'react';
import { openPage } from './page.mjs';

test('请求提示时按完整字符截取前 80 个字', async (t) => {
  const page = await openPage(t);
  const { api } = await page.load('data/api.ts');
  const { useSuggestions } = await page.load('data/suggestions.ts');
  const query = '图'.repeat(79) + '𠮷';
  let sent;
  api.suggestions = async (q) => { sent = q; return { data: [] }; };
  t.mock.timers.enable({ apis: ['setTimeout'] });
  Object.assign(window, { setTimeout, clearTimeout });
  await page.show(() => useSuggestions(query + '野'));
  await act(() => t.mock.timers.tick(80));
  assert.equal(sent, query);
});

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

test('退格到同一个词重查后，先前迟到的提示不能覆盖新缓存', async (t) => {
  const page = await openPage(t);
  const { api } = await page.load('data/api.ts');
  const { useSuggestions } = await page.load('data/suggestions.ts');
  const old = Promise.withResolvers();
  const latest = Promise.withResolvers();
  const requests = [old, latest];
  api.suggestions = () => requests.shift().promise;
  t.mock.timers.enable({ apis: ['setTimeout'] });
  Object.assign(window, { setTimeout, clearTimeout });
  let type;
  const words = await page.show(() => {
    const [value, setValue] = useState('经');
    type = setValue;
    return useSuggestions(value);
  });
  await act(() => t.mock.timers.tick(80));
  await act(() => type('经济'));
  await act(() => type('经'));
  await act(() => t.mock.timers.tick(80));
  await act(async () => latest.resolve({ data: ['经典萌图'] }));
  await act(async () => old.resolve({ data: ['旧候选'] }));
  await act(() => type('经济'));
  await act(() => type('经'));
  assert.deepEqual(words(), ['经典萌图']);
});
