import assert from 'node:assert/strict';
import test from 'node:test';
import { act } from 'react';
import { openPage } from './page.mjs';

const entries = [{ digest: 'a', name: '1.png' }, { digest: 'b', name: '2.png' }];
const preview = { folder: 'inbox', total: 124, pictures: entries };

async function openPreview(t, respond) {
  const page = await openPage(t);
  t.mock.timers.enable({ apis: ['setTimeout'] });
  Object.assign(window, { setTimeout, clearTimeout });
  t.mock.method(globalThis, 'fetch', respond);
  const { useInboxPreview } = await page.load('admin/features/overview/useInboxPreview.ts');
  return page.show(useInboxPreview);
}

test('先显示待审预览，查重期间队列变化只更新同一张图的提示', async (t) => {
  const matches = Promise.withResolvers();
  const current = await openPreview(t, async (path) => {
    if (path === 'inbox?preview=waiting') return Response.json(preview);
    assert.equal(path, 'inbox?preview=similar');
    return matches.promise;
  });
  assert.deepEqual(current().preview, preview);
  await act(async () => matches.resolve(Response.json({
    ...preview, pictures: [{ ...entries[1], similar: 6 }, { digest: 'c', similar: 7 }],
  })));
  assert.deepEqual(current().preview.pictures.map(p => [p.digest, p.similar]), [['a', undefined], ['b', 6]]);
});

test('查重超时保留图片，可单独重试，兼容仍在运行的旧后台', async (t) => {
  let retry = false;
  const current = await openPreview(t, async (path, { signal }) => {
    if (retry) return Response.json({
      folder: 'inbox',
      pictures: Array.from({ length: 12 }, (_, i) => ({
        digest: String(i), state: i < 2 ? 'accepted' : 'waiting', similar: null,
      })),
    });
    if (path === 'inbox?preview=waiting') return Response.json(preview);
    return new Promise((_, reject) => signal.addEventListener('abort', () => reject(signal.reason)));
  });
  await act(async () => t.mock.timers.tick(15_000));
  assert.match(current().problem, /超时/);
  assert.deepEqual(current().preview, preview);
  retry = true;
  await act(async () => current().retry());
  assert.equal(current().problem, '');
  assert.equal(current().preview.total, 10);
  assert.equal(current().preview.pictures.length, 8);
  assert.equal(current().preview.pictures[0].digest, '2');
});
