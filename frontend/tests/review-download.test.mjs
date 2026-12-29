import assert from 'node:assert/strict';
import test from 'node:test';
import { openPage } from './page.mjs';

for (const decision of ['keep', 'skip', null]) {
  test(`发现更大版本时等待选择，关闭不记作跳过（${decision}）`, async t => {
    const page = await openPage(t);
    window.clearTimeout = clearTimeout;
    globalThis.document = { createElement: () => ({}), querySelectorAll: () => [] };
    const { downloadPictures } = await page.load('admin/features/review/intake.ts');
    const larger = { state: 'larger', digest: 'new', added: false, width: 900, height: 600,
      existing: { digest: 'old', width: 225, height: 150 } };
    const requests = [];
    t.mock.method(globalThis, 'fetch', async (_, init) => {
      const body = JSON.parse(init.body);
      requests.push(body);
      if (!body.decision) return Response.json(larger);
      const added = body.decision === 'keep';
      return Response.json({ state: 'waiting', digest: added ? 'new' : 'old', added });
    });
    const item = { title: '大图', token: 'T' };
    const batch = await downloadPictures([item], async (current, match) => {
      assert.equal(current, item);
      assert.deepEqual(match, larger);
      return decision;
    });
    if (decision) {
      assert.deepEqual(requests, [{ token: 'T' }, { token: 'T', existing: 'old', decision }]);
      assert.equal(batch.pictures[0].added, decision === 'keep');
    } else {
      assert.deepEqual(requests, [{ token: 'T' }]);
      assert.equal(batch.pictures.length, 0);
      assert.equal(batch.refused.length, 1);
    }
  });
}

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
    return { digest: token, state: 'waiting', added: token === '新图', undo_token: token === '新图' ? '凭据' : undefined };
  };
  const batch = await downloadPictures(items);
  assert.deepEqual(requested, ['新图', '重复', '出错']);
  assert.deepEqual(batch.refused, [{ name: '出错', reason: '原件不符' }]);
  assert.deepEqual(batch.left, [items[3]]);
  const undo = t.mock.method(globalThis, 'fetch', async () => Response.json({ removed: ['新图'] }));
  assert.deepEqual(await takeBack(batch), { removed: 1, restored: 0, retry: [] });
  const [path, request] = undo.mock.calls[0].arguments;
  assert.equal(path, 'inbox/undo');
  assert.deepEqual(JSON.parse(request.body), { digests: ['新图'], undo_tokens: { 新图: '凭据' } });
});
