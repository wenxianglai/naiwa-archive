import assert from 'node:assert/strict';
import test from 'node:test';
import { openPage } from './page.mjs';

test('下载中断后显示已加入的图片，撤销时只拿走本批新文件', async (t) => {
  const page = await openPage(t);
  window.clearTimeout = clearTimeout;
  globalThis.document = { createElement: () => ({}), querySelectorAll: () => [] };
  const { api } = await page.load('admin/data/api.ts');
  const { downloadPictures, takeBack } = await page.load('admin/features/review/intake.ts');
  const items = ['新图', '重复', '出错', '未下载'].map((title) => ({ title, token: title, bytes: 500 }));
  const requested = [];
  api.downloadToInbox = async (token) => {
    requested.push(token);
    if (token === '出错') throw new Error('原件不符');
    return { digest: token, state: 'waiting', added: token === '新图' };
  };
  const batch = await downloadPictures(items);
  assert.deepEqual(requested, ['新图', '重复', '出错']);
  assert.deepEqual(batch.refused, [{ name: '出错', reason: '原件不符' }]);
  assert.deepEqual(batch.left, [items[3]]);
  api.undoAdd = async (digests) => {
    assert.deepEqual(digests, ['新图']);
    return { removed: digests };
  };
  assert.deepEqual(await takeBack(batch), { removed: 1, restored: 0 });
});
