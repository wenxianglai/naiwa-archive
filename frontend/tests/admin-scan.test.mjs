import assert from 'node:assert/strict';
import test from 'node:test';
import { act } from 'react';
import { openPage } from './page.mjs';

const model = { answer: 'yes', series: '日常', tag: ['开心', '挥手'] };
const picture = (digest) => ({
  digest, name: digest + '.png', state: 'waiting', model: null, similar: null, twin: null, restore_issues: [],
});

// 用真的审核台和请求封装，只替换图片、浏览器存储和后台。
async function review(t, answer, first = picture('a'), rest = [picture('b')]) {
  const page = await openPage(t);
  globalThis.document = { querySelector: () => null, createElement: () => ({}) };
  globalThis.Image = class {
    async decode() {}
  };
  const saved = new Map();
  const original = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  t.after(() => {
    if (original) Object.defineProperty(globalThis, 'localStorage', original);
    else delete globalThis.localStorage;
    delete globalThis.document;
    delete globalThis.Image;
  });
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
    if (path === 'inbox?review=true' || path.startsWith('inbox?review=true&focus=')) return Response.json({ pictures: [first, ...rest], light: true });
    if (path === 'vocabulary') return Response.json({ series: [], tag: [] });
    requests.push({ path, ...options });
    const data = await answer(requests.length);
    return data instanceof Response ? data : Response.json(data);
  });
  const actions = await page.load('admin/features/review/desk.ts');
  const { desk, openDesk, openEntry, entryWith, changeForm } = actions;
  const { useAnalysis } = await page.load('admin/features/review/useAnalysis.ts');
  const { useInboxScan } = await page.load('admin/features/review/useInboxScan.ts');
  const { isIn, remarkOn } = await page.load('admin/features/review/opinion.ts');
  t.mock.timers.enable({ apis: ['setTimeout'] });
  Object.assign(window, { setTimeout, clearTimeout });
  return {
    requests, saved, isIn, remarkOn, actions,
    current: desk.get,
    ids: () => desk.get().list.map((row) => row.digest),
    watch: async () => {
      await openDesk();
      return page.show(() => {
        const { analysis, tab, shown } = desk.use();
        useInboxScan(analysis === 'light' && tab === 'waiting');
        useAnalysis(shown?.digest);
      });
    },
    move: (digest) => act(() => openEntry(entryWith(digest))),
    edit: (change) => act(() => changeForm({ ...desk.get().form, ...change })),
    tick: (ms) => act(() => t.mock.timers.tick(ms)),
    leave: () => page.show(() => null),
  };
}

test('待审默认看全部，按否定、存疑、未扫描、肯定稳定排序，待修复与重复提示都保留', async (t) => {
  const row = (id, answer) => ({ ...picture(id), model: { ...model, answer } });
  const r = await review(t, () => null, row('a', 'yes'), [
    picture('b'), row('c', 'unsure'), { ...row('d', 'no'), twin: 'a', restore_issues: ['watermark'] },
    row('e', 'no'), row('f', 'unsure'),
  ]);
  await r.actions.openDesk();
  assert.equal(r.current().group, 'all');
  assert.deepEqual(r.ids(), ['d', 'e', 'c', 'f', 'b', 'a']);
  assert.equal(r.current().shown.digest, 'd');
  assert.match(r.remarkOn(r.current().shown), /去水印.*模型觉得不是.*可能重复/);
  await r.actions.filterBy({ ...r.current().filters, order: 'queue' });
  assert.deepEqual(r.ids(), ['a', 'b', 'c', 'd', 'e', 'f']);
  assert.equal(r.current().shown.digest, 'd');
  await r.actions.switchGroup('restore');
  assert.deepEqual(r.ids(), ['d']);
  await r.actions.switchGroup('clear');
  assert.deepEqual(r.ids(), ['a']);
  await r.actions.switchGroup('all');
  assert.equal(r.ids().length, 6);
  assert.deepEqual(r.requests, []);
});

test('刷新后保留筛选、当前页、图片和草稿，直接打开链接仍能看到其他组', async (t) => {
  const rows = Array.from({ length: 24 }, (_, i) => picture(String(i)));
  rows[0].model = model;
  const r = await review(t, () => null, rows[0], rows.slice(1));
  const { openDesk, switchGroup, filterBy, searchFor, movePage, queuePage } = r.actions;
  await openDesk();
  await switchGroup('rest');
  await filterBy({ ...r.current().filters, state: 'untagged', order: 'queue' });
  await searchFor('.png');
  await movePage(1);
  await movePage(1);
  await r.edit({ name: '新草稿' });
  const { shown, tab, group, filters, query } = r.current();
  await openDesk(shown.digest, { tab, group, filters, query });
  assert.equal(r.current().shown.digest, shown.digest);
  assert.equal(r.current().form.name, '新草稿');
  assert.equal(r.current().query, query);
  assert.equal(r.current().group, group);
  assert.deepEqual(r.current().filters, filters);
  assert.equal(queuePage().start, 20);
  assert.equal(queuePage().total, 23);
  await r.edit({ tags: { chosen: ['开心'], text: '' } });
  await openDesk(shown.digest, { tab, group, filters, query });
  assert.equal(r.current().shown?.digest, shown.digest);
  assert.equal(r.current().pinned, shown.digest);
  assert.ok(!r.actions.batchEntries().some(entry => entry.digest === shown.digest));
  await openDesk('0');
  assert.equal(r.current().shown.digest, '0');
  assert.equal(queuePage().total, 24);
});

test('只读取已知待审图的扫描结果，排序变化不切图、不覆盖草稿、修复、对照图和退回原因', async (t) => {
  const scan = { version: 'light-1', answers: { a: 'yes', b: 'no', c: 'unsure', d: 'no', unknown: 'yes' } };
  const r = await review(t, () => scan, {
    ...picture('a'), similar: 3, restore_issues: ['watermark'],
  }, [picture('b'), { ...picture('c'), state: 'accepted' }, { ...picture('d'), state: 'rejected' }]);
  await r.watch();
  await r.edit({ name: '我写的', tags: { chosen: [], text: '还在输入' } });
  await act(() => {
    r.actions.askReason();
    r.actions.pickReason('带广告');
  });
  const draft = r.saved.get('naiwa:v1:a');
  const before = r.current();
  await r.tick(0);
  const after = r.current();
  assert.deepEqual(r.ids(), ['b', 'a']);
  assert.equal(after.shown, after.list[1]);
  assert.equal(after.shown.model.answer, 'yes');
  assert.equal(after.shown.similar, 3);
  assert.deepEqual(after.shown.restore_issues, ['watermark']);
  assert.equal(r.isIn('clear', after.shown), false);
  for (const key of ['form', 'images', 'isAsking', 'reason', 'formNumber']) assert.equal(after[key], before[key]);
  assert.equal(r.saved.get('naiwa:v1:a'), draft);
  assert.deepEqual(after.entries.map((entry) => entry.state), ['waiting', 'waiting', 'accepted', 'rejected']);
  assert.deepEqual(after.entries.slice(2), before.entries.slice(2));
  assert.equal(r.requests.length, 1);
  assert.equal(r.requests[0].path, 'inbox/scan');
  assert.equal(r.requests[0].method ?? 'GET', 'GET');
  assert.equal(r.requests[0].headers['X-Naiwa-Admin'], '1');
  await r.tick(30_000);
  assert.equal(r.current(), after);
});

test('保留显式分组、搜索和顺序，刚离开分组的当前图片在切图后才移出视图', async (t) => {
  const r = await review(t, () => ({ version: 'light-1', answers: { a: 'yes', c: 'no' } }),
    picture('a'), [picture('b'), picture('c')]);
  await r.watch();
  await act(() => r.actions.filterBy({ ...r.current().filters, order: 'queue' }));
  await act(() => r.actions.searchFor('.png'));
  await act(() => r.actions.switchGroup('rest'));
  await r.tick(0);
  assert.equal(r.current().shown.digest, 'a');
  assert.equal(r.current().group, 'rest');
  assert.deepEqual(r.actions.batchEntries().map((entry) => entry.digest), ['b', 'c']);
  assert.equal(r.current().filters.order, 'queue');
  assert.equal(r.current().query, '.png');
  await r.move('b');
  assert.deepEqual(r.ids(), ['b', 'c']);
});

test('扫描使搜索首次命中时打开对应图片，恢复全部后不漏图', async (t) => {
  const r = await review(t, () => ({ version: 'light-1', answers: { b: 'no' } }));
  await r.watch();
  await act(() => r.actions.searchFor('模型觉得不是'));
  assert.equal(r.current().shown, undefined);
  await r.tick(0);
  assert.deepEqual(r.ids(), ['b']);
  assert.equal(r.current().shown.digest, 'b');
  await act(() => r.actions.searchFor(''));
  assert.deepEqual(r.ids(), ['b', 'a']);
});

test('当前图离开分组后重新检测，切换图片不会漏掉原图', async (t) => {
  const r = await review(t, () => ({ version: 'light-1', answers: { a: 'yes', b: 'no' } }));
  await r.watch();
  await act(() => r.actions.switchGroup('rest'));
  await r.tick(0);
  assert.equal(r.current().pinned, 'a');
  await act(() => r.actions.markRestore('a', []));
  await r.move('b');
  assert.equal(r.current().group, 'all');
  assert.deepEqual(r.ids(), ['b', 'a']);
});

test('人工决定后按最新扫描结果打开队首，保留其他待审图片', async (t) => {
  const a = picture('a'), b = picture('b'), c = picture('c');
  const r = await review(t, () => {
    a.state = 'rejected';
    c.model = { answer: 'no', tag: [], series: null };
    return {};
  }, a, [b, c]);
  document.querySelectorAll = () => [];
  await r.watch();
  assert.deepEqual(r.requests, []);
  await act(() => r.actions.pickReason('不合适'));
  await act(() => r.actions.reject());
  assert.equal(r.requests.length, 1);
  assert.equal(r.requests[0].method, 'PUT');
  assert.equal(r.requests[0].path, 'inbox/a');
  assert.deepEqual(r.ids(), ['c', 'b']);
  assert.equal(r.current().shown.digest, 'c');
});

test('请求串行，旧快照不覆盖重载后的队列，换页时取消请求并忽略迟到的响应', async (t) => {
  const old = Promise.withResolvers();
  const late = Promise.withResolvers();
  const a = picture('a');
  const r = await review(t, (n) => n === 1 ? old.promise : late.promise,
    a, [picture('b'), { ...picture('c'), state: 'rejected' }]);
  await r.watch();
  await r.tick(0);
  await r.tick(30_000);
  assert.equal(r.requests.length, 1);
  a.model = model;
  await act(() => r.actions.refreshAfterDrafts([a, ...r.current().entries.slice(1)]));
  await act(async () => old.resolve({ version: 'light-1', answers: { a: 'no' } }));
  assert.equal(r.current().shown.model.answer, 'yes');
  await r.tick(4_000);
  await act(() => r.actions.switchTab('rejected'));
  assert.equal(r.requests[1].signal.aborted, true);
  await act(async () => late.resolve({ version: 'light-1', answers: { a: 'no', c: 'yes' } }));
  await r.tick(60_000);
  assert.deepEqual(r.ids(), ['c']);
  assert.equal(r.current().shown.model, null);
  assert.equal(r.actions.entryWith('a').model.answer, 'yes');
  assert.equal(r.requests.length, 2);
});

test('轻量配置暂时不可读时撤销过期建议，恢复后继续轮询', async (t) => {
  const r = await review(t, (n) => n === 2
    ? { version: null, unavailable: true, answers: {} }
    : { version: 'light-' + n, answers: { a: n === 1 ? 'yes' : 'no' } });
  await r.watch();
  await r.tick(0);
  assert.equal(r.isIn('clear', r.current().shown), true);
  await r.tick(4_000);
  assert.equal(r.current().shown.model, null);
  assert.equal(r.isIn('clear', r.current().shown), false);
  await r.tick(15_000);
  assert.equal(r.current().shown.model.answer, 'no');
});

test('未启用扫描和旧后台不影响人工编辑，也不反复请求', async (t) => {
  const r = await review(t, (n) => n === 1 ? { version: null, answers: { a: 'no' } } : new Response(null, { status: 404 }));
  for (let n = 1; n <= 2; n++) {
    await r.watch();
    await r.tick(0);
    await r.edit({ name: '手动' });
    await r.tick(60_000);
    assert.equal(r.current().shown.model, null);
    assert.equal(r.current().form.name, '手动');
    assert.equal(r.requests.length, n);
    await r.leave();
  }
});

test('版本更新后清除过期判断，保留人工草稿和水印检查，未扫描的也能继续审核', async (t) => {
  const r = await review(t, () => ({ version: 'light-2', answers: { b: 'yes' } }),
    { ...picture('a'), model, draft: { name: '手写草稿' } },
    [{ ...picture('b'), model: { ...model, answer: 'no' } }]);
  await r.watch();
  assert.deepEqual(r.ids(), ['b', 'a']);
  await r.tick(0);
  assert.deepEqual(r.ids(), ['a', 'b']);
  assert.equal(r.current().shown.digest, 'b');
  assert.deepEqual(r.current().shown.model, model);
  await r.move('a');
  assert.equal(r.current().shown.model, null);
  assert.ok(!r.isIn('clear', r.current().shown));
  assert.equal(r.current().form.name, '手写草稿');
  assert.deepEqual(r.current().shown.restore_issues, []);
});

test('指针按住时先不挪动队列，松开后继续轮询', async (t) => {
  const r = await review(t, () => ({ version: 'light-1', answers: { b: 'no' } }));
  await r.watch();
  document.querySelector = () => ({});
  await r.tick(0);
  assert.deepEqual(r.ids(), ['a', 'b']);
  document.querySelector = () => null;
  await r.tick(4_000);
  assert.deepEqual(r.ids(), ['b', 'a']);
  assert.equal(r.current().shown.digest, 'a');
});
