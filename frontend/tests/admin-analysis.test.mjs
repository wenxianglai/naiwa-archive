import assert from 'node:assert/strict';
import test from 'node:test';
import { act } from 'react';
import { openPage } from './page.mjs';

const model = { answer: 'yes', series: '日常', tag: ['开心', '挥手'] };
const ready = { status: 'ready', model, twin: 'b' };
const picture = (digest) => ({
  digest, name: digest + '.png', state: 'waiting', model: null, similar: null, twin: null,
});

// 用真的审核台和请求封装，只替换图片、浏览器存储和后台。
async function review(t, answer, first = picture('a')) {
  const page = await openPage(t);
  globalThis.document = { querySelector: () => null, querySelectorAll: () => [], createElement: () => ({}) };
  globalThis.Image = class {
    async decode() {}
  };
  const saved = new Map();
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: (key) => saved.get(key) ?? null,
      setItem: (key, value) => saved.set(key, value),
      removeItem: (key) => saved.delete(key),
    },
  });
  const requests = [];
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    if (path === 'inbox?review=true') return Response.json({ pictures: [first, picture('b')] });
    if (path === 'vocabulary') return Response.json({ series: [], tag: [] });
    requests.push({ path, ...options });
    return Response.json(await answer(requests.length));
  });
  const { desk, openDesk, openEntry, entryWith, changeForm, acceptTogether } = await page.load('admin/features/review/desk.ts');
  const { useAnalysis } = await page.load('admin/features/review/useAnalysis.ts');
  const { labelsIn } = await page.load('admin/labels.ts');
  const { isIn, doubtAbout, remarkOn } = await page.load('admin/features/review/opinion.ts');
  t.mock.timers.enable({ apis: ['setTimeout'] });
  Object.assign(window, { setTimeout, clearTimeout });
  return {
    requests, saved, isIn, doubtAbout, remarkOn,
    load: page.load,
    current: desk.get,
    together: (entries) => act(() => acceptTogether(entries)),
    labels: () => labelsIn(desk.get().form),
    start: async () => {
      await openDesk();
      return page.show(() => useAnalysis(desk.use().shown.digest));
    },
    move: (digest) => act(() => openEntry(entryWith(digest))),
    edit: (change) => act(() => changeForm({ ...desk.get().form, ...change })),
    tick: (ms) => act(() => t.mock.timers.tick(ms)),
    leave: () => page.show(() => null),
  };
}

test('只识别当前图，等待后填入合集和标签，索引完成后从队列重复图换成馆藏对照', async (t) => {
  const replies = [{ status: 'pending' }, { ...ready, indexing: true },
    { ...ready, similar: 12, twin: null, indexing: false }];
  const r = await review(t, (n) => replies[n - 1]);
  const notice = await r.start();
  assert.equal(r.labels().name, 'a');
  await r.tick(150);
  assert.match(notice(), /正在识别/);
  await r.tick(800);
  assert.match(notice(), /比对更多/);
  assert.deepEqual(r.labels(), { name: 'a', series: model.series, tag: model.tag });
  const { shown, list, images } = r.current();
  assert.equal(list[0], shown);
  assert.equal(r.isIn('clear', shown), false);
  assert.equal(r.doubtAbout(shown).note, '可能重复');
  assert.equal(images.other.src, 'inbox/b/image');
  await r.edit({ tags: { chosen: [], text: '在写' } });
  await r.tick(15_000);
  assert.equal(notice(), '');
  assert.equal(r.current().shown.similar, 12);
  assert.equal(r.current().shown.twin, null);
  assert.equal(r.isIn('clear', r.current().shown), false);
  assert.equal(r.current().form.tags.text, '在写');
  await r.tick(30_000);
  assert.equal(r.requests.length, 3);
  for (const request of r.requests) {
    assert.equal(request.path, 'inbox/a/analyze');
    assert.equal(request.method, 'POST');
    assert.equal(request.headers['X-Naiwa-Admin'], '1');
    assert.equal(request.body, undefined);
  }
});

test('查重中即使没有重复提示也要留在队列，查完后才能一起通过', async (t) => {
  const r = await review(t, (n) => ({ status: 'ready', model, indexing: n === 1 }));
  await r.start();
  await r.tick(150);
  const { shown, entries } = r.current();
  assert.equal(r.isIn('clear', shown), false);
  assert.equal(r.isIn('rest', entries[0]), true);
  assert.match(r.remarkOn(shown), /查重/);
  await r.tick(15_000);
  assert.equal(r.current().shown.indexing, false);
  assert.equal(r.isIn('clear', r.current().shown), true);
});

test('一起通过提交前重新读取队列，跳过打开弹窗后才开始查重的图片', async (t) => {
  const first = { ...picture('a'), model, indexing: false };
  const r = await review(t, () => ({ status: 'imported', id: 1 }), first);
  await r.start();
  const chosen = r.current().list.filter((entry) => r.isIn('clear', entry));
  assert.equal(chosen.length, 1);
  first.indexing = true;
  await r.together(chosen);
  assert.deepEqual(r.requests, []);
});

test('手选批量通过要先预览查重提示，一起通过不能代为确认', async (t) => {
  const first = { ...picture('a'), model, indexing: true };
  const r = await review(t, () => ({ status: 'imported', id: 1 }), first);
  const { preview, decidePlan } = await r.load('admin/features/review/batch.ts');
  const { acceptRound } = await r.load('admin/features/review/together.ts');
  await acceptRound({ left: [first], accepted: [], refused: [] }, () => true);
  const stale = preview([{ ...first, indexing: false }]);
  assert.equal((await decidePlan(stale, null)).changed, 0);
  assert.deepEqual(r.requests, []);
  assert.equal((await decidePlan(preview([first]), null)).changed, 1);
  assert.equal(r.requests[0].path, 'inbox/a/accept?bulk=true&expected_indexing=true');
});

test('完整草稿和手动清空的输入都优先于迟到的建议', async (t) => {
  const r = await review(t, () => ready);
  const draft = { name: '我取的名字', tag: ['早安'], series: null };
  r.saved.set('naiwa:v1:a', JSON.stringify(draft));
  await r.start();
  await r.tick(150);
  assert.deepEqual(r.labels(), draft);
  await r.move('b');
  await r.edit({ name: '临时' });
  await r.edit({ name: '' });
  await r.tick(150);
  assert.deepEqual(r.labels(), { name: null, series: null, tag: [] });
  assert.deepEqual(r.current().shown.model, model);
  await r.move('a');
  await r.move('b');
  await r.tick(150);
  assert.deepEqual(r.labels(), { name: null, series: null, tag: [] });
  assert.deepEqual(r.requests.map(({ path }) => path), ['inbox/a/analyze', 'inbox/b/analyze', 'inbox/b/analyze']);
});

test('相似图互指时保留一张对照图，切换图片不会把整组都标成重复', async (t) => {
  const r = await review(t, (n) => ({ ...ready, twin: n === 2 ? 'a' : 'b' }));
  await r.start();
  await r.tick(150);
  await r.move('b');
  await r.tick(150);
  assert.equal(r.current().shown.twin, null);
  assert.equal(r.current().images.other, undefined);
  assert.equal(r.isIn('clear', r.current().shown), true);
  await r.move('a');
  await r.tick(150);
  assert.deepEqual(r.current().entries.map(({ twin }) => twin), ['b', null]);
});

test('识别为非奶蛙或不确定只提示，均保留在待审核', async (t) => {
  const r = await review(t, (n) => ({
    status: 'ready', model: { answer: n === 1 ? 'no' : 'unsure', series: null, tag: [] },
  }));
  await r.start();
  await r.tick(150);
  assert.equal(r.doubtAbout(r.current().shown).reason, '不是奶蛙');
  await r.move('b');
  await r.tick(150);
  const { shown } = r.current();
  assert.equal(r.doubtAbout(shown).note, '');
  assert.equal(r.remarkOn(shown), '');
  assert.equal(r.doubtAbout(shown).reason, null);
  assert.equal(r.isIn('rest', shown), true);
  assert.equal(r.isIn('clear', shown), false);
  assert.deepEqual(r.current().entries.map(({ state }) => state), ['waiting', 'waiting']);
  assert.deepEqual(r.requests.map(({ path }) => path), ['inbox/a/analyze', 'inbox/b/analyze']);
});

test('切图和离开时取消识别，迟到的响应不能改动下一张，也不继续轮询', async (t) => {
  const late = Promise.withResolvers();
  const r = await review(t, (n) => n === 1 ? late.promise : { status: 'pending' });
  await r.start();
  await r.tick(150);
  await r.tick(30_000);
  assert.equal(r.requests.length, 1);
  await r.move('b');
  assert.equal(r.requests[0].signal.aborted, true);
  await act(async () => late.resolve(ready));
  assert.equal(r.current().shown.model, null);
  await r.tick(150);
  assert.equal(r.requests[1].path, 'inbox/b/analyze');
  await r.leave();
  await r.tick(30_000);
  assert.equal(r.requests.length, 2);
});

test('缺少模型或断网时保留缓存和手动审核，停止重试', async (t) => {
  const r = await review(t, (n) => {
    if (n === 1) return { status: 'unavailable', message: '没有安装模型' };
    throw new Error('断网');
  }, { ...picture('a'), model });
  const notice = await r.start();
  await r.tick(150);
  assert.equal(notice(), '没有安装模型');
  assert.equal(r.labels().series, model.series);
  await r.move('b');
  await r.tick(150);
  assert.match(notice(), /手动审核/);
  await r.edit({ name: '手动命名' });
  assert.equal(r.labels().name, '手动命名');
  await r.tick(30_000);
  assert.equal(r.requests.length, 2);
});
