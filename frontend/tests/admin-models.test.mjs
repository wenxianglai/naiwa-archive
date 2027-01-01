import assert from 'node:assert/strict';
import test from 'node:test';
import { act, createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { MemoryRouter } from 'react-router-dom';
import { openPage } from './page.mjs';

const entry = (digest) => ({
  digest, name: digest + '.png', state: 'waiting', width: 120, height: 120, bytes: 2048, model: null,
});
const suggestion = { name: '放假', tag: ['开心'], series: '休息', answer: 'yes', version: 'test-v1' };
const status = {
  connected: true, operator: true,
  jobs: { b: 'running', c: 'queued', d: 'failed' }, results: { d: suggestion, e: suggestion },
};

test('跑模型紧随服务器，对所有管理员显示同一组缩略图和已回传的结果', async (t) => {
  const page = await openPage(t);
  globalThis.document = { createElement: () => ({}) };
  t.after(() => { delete globalThis.document; });
  window.location = { hostname: 'localhost' };
  const { Header } = await page.load('admin/components/Header.tsx');
  const { waiting, activityName } = await page.load('admin/data/status.ts');
  // 顶栏的两个浏览器 store 在服务端渲染测试中直接读当前值。
  for (const store of [waiting, activityName]) t.mock.method(store, 'use', store.get);
  const markup = (child) => renderToStaticMarkup(createElement(MemoryRouter, { initialEntries: ['/models'] }, child));
  const header = markup(createElement(Header));
  assert.match(header, /服务器<\/a><a [^>]*aria-current="page"[^>]*href="\/models"[^>]*>跑模型/);
  const { ModelQueue } = await page.load('admin/pages/ModelsPage.tsx');
  const entries = ['a', 'b', 'c', 'd', 'e'].map(entry);
  entries.push({ ...entry('f'), state: 'rejected' }, { ...entry('g'), state: 'accepted' });
  const render = (status, problem = '') =>
    markup(createElement(ModelQueue, { entries, status, problem, busy: false }));
  for (const view of [{ ...status, operator: false }, { ...status, connected: false }, status]) {
    const html = render(view);
    assert.equal((html.match(/<img/g) ?? []).length, 5);
    assert.match(html, /inbox\/a\/image\?thumbnail=1/);
    assert.match(html, /href="\/review\/d"/);
    assert.doesNotMatch(html, /[fg]\.png/);
    assert.match(html, /排队中/);
    assert.match(html, /运行中/);
    assert.match(html, /上次结果 · test-v1/);
    for (const word of ['放假', '休息', '开心', '是奶蛙']) assert.ok(html.includes(word));
    if (view.connected && view.operator) {
      assert.match(html, /开始运行并回传/);
      assert.equal((html.match(/type="checkbox"/g) ?? []).length, 3);
      assert.doesNotMatch(html, /checked=""/);
    } else {
      assert.doesNotMatch(html, /type="checkbox"|开始运行并回传/);
      assert.match(html, view.connected ? /仅可查看/ : /未连接/);
    }
  }
  const failed = render(undefined, '连接失败');
  assert.match(failed, /连接失败/);
  assert.doesNotMatch(failed, /type="checkbox"|开始运行并回传/);
});

test('筛选和任务资格只取待审图，跳过进行中的任务、过大或尺寸未知的图片', async (t) => {
  const page = await openPage(t);
  const { queueFor, filterRows, PAGE_SIZE } = await page.load('admin/features/models/queue.ts');
  const entries = ['a', 'b', 'c', 'd', 'e'].map(entry);
  entries.push({ ...entry('big'), bytes: 32 * 1024 ** 2 + 1 }, { ...entry('broken'), width: undefined });
  const rows = queueFor(entries, status);
  assert.equal(PAGE_SIZE, 32);
  assert.deepEqual(rows.filter((row) => row.selectable).map((row) => row.entry.digest), ['a', 'd', 'e']);
  assert.equal(filterRows(rows, 'manual', '').length, 2);
  assert.equal(filterRows(rows, 'active', '').length, 2);
  assert.equal(filterRows(rows, 'failed', '休息')[0].result, suggestion);
  assert.equal(filterRows(rows, 'done', '开心')[0].entry.digest, 'e');
  assert.equal(filterRows(rows, 'all', '放假').length, 2);
  assert.equal(filterRows(rows, 'idle', 'A.PNG').length, 1);
  for (const view of [undefined, { ...status, operator: false }, { ...status, connected: false }]) {
    assert.ok(queueFor(entries, view).every((row) => !row.selectable));
  }
});

test('轮询仅读状态，离开时中止。手动开始只提交所选摘要', async (t) => {
  const page = await openPage(t);
  const { useModelStatus } = await page.load('admin/features/models/useModelStatus.ts');
  const { api } = await page.load('admin/data/api.ts');
  const requests = [];
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    requests.push({ path, ...options });
    return Response.json(path === 'model-review' ? status : { queued: 1 });
  });
  t.mock.timers.enable({ apis: ['setTimeout'] });
  Object.assign(window, { setTimeout, clearTimeout });
  const received = [];
  await page.show(() => useModelStatus(true, (next) => received.push(next)));
  await act(() => t.mock.timers.tick(8000));
  await page.show(() => null);
  await act(() => t.mock.timers.tick(30000));
  assert.deepEqual(received, [status, status]);
  assert.equal(requests.length, 2);
  for (const request of requests) {
    assert.equal(request.path, 'model-review');
    assert.equal(request.method ?? 'GET', 'GET');
    assert.equal(request.signal.aborted, true);
  }
  assert.deepEqual(await api.startModelReview(['a']), { queued: 1 });
  assert.equal(requests[2].path, 'model-review/start');
  assert.equal(requests[2].method, 'POST');
  assert.deepEqual(JSON.parse(requests[2].body), { digests: ['a'] });
  assert.equal(requests[2].headers['X-Naiwa-Admin'], '1');
});

test('其他管理员上传或审核后才重读队列，手动刷新不重复请求，离开后忽略迟到的队列', async (t) => {
  const page = await openPage(t);
  const { useModelInbox, useModelStatus } = await page.load('admin/features/models/useModelStatus.ts');
  const { waiting } = await page.load('admin/data/status.ts');
  const initial = { inbox_revision: 'one', pictures: [entry('a')] };
  const next = { inbox_revision: 'two', pictures: [entry('b'), entry('c'), { ...entry('a'), state: 'accepted' }] };
  let revision = initial.inbox_revision;
  const pending = [];
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    if (path === 'model-review') return Response.json({ ...status, inbox_revision: revision });
    assert.equal(path, 'inbox');
    const read = Promise.withResolvers();
    pending.push({ ...read, signal: options.signal });
    return Response.json(await read.promise);
  });
  t.mock.timers.enable({ apis: ['setTimeout'] });
  Object.assign(window, { setTimeout, clearTimeout });
  const tick = () => act(() => t.mock.timers.tick(8000));
  const current = await page.show(() => {
    const inbox = useModelInbox(initial);
    useModelStatus(true, inbox.sync);
    return inbox;
  });
  revision = undefined;
  await tick();
  assert.equal(pending.length, 0);
  revision = next.inbox_revision;
  await tick();
  await tick();
  await current().refresh();
  assert.equal(pending.length, 1);
  assert.deepEqual(current().entries, initial.pictures);
  await act(async () => pending[0].resolve(next));
  assert.deepEqual(current().entries, next.pictures);
  assert.equal(waiting.get(), 2);
  await tick();
  assert.equal(pending.length, 1);

  revision = 'three';
  await tick();
  assert.equal(pending.length, 2);
  await page.show(() => null);
  assert.equal(pending[1].signal.aborted, true);
  await act(async () => pending[1].resolve(initial));
  assert.equal(waiting.get(), 2);
});
