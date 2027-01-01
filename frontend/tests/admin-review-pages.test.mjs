import assert from 'node:assert/strict';
import test from 'node:test';
import { openPage } from './page.mjs';

const pictures = (state, length) => Array.from({ length }, (_, i) => ({
  digest: state + (i + 1), name: (i + 1) + '.png', state, meme: i + 1, model: null, similar: null, twin: null,
}));
const approved = pictures('accepted', 43);

async function review(t, data) {
  const page = await openPage(t);
  globalThis.document = { querySelector: () => null, createElement: () => ({}) };
  const loaded = [];
  globalThis.Image = class {
    set src(url) { loaded.push(url); }
    async decode() {}
  };
  Object.assign(window, { setTimeout, clearTimeout });
  const { api } = await page.load('admin/data/api.ts');
  t.mock.method(api, 'names', async () => ({ tag: [], series: [] }));
  t.mock.method(api, 'inbox', async () => ({ folder: 'test', ...data }));
  const desk = await page.load('admin/features/review/desk.ts');
  return { ...desk, api, loaded };
}

test('本地队列按 10 张翻页，末项不提前加载下一页，搜索、返回和深链接定位到选中图', async t => {
  const r = await review(t, { pictures: [...pictures('waiting', 42), ...approved] });
  await r.openDesk();
  assert.deepEqual(r.queuePage().rows, pictures('waiting', 10));
  await r.openEntry(r.desk.get().list[9]);
  assert.ok(!r.loaded.includes('inbox/waiting11/image'));
  await r.movePage(1);
  assert.equal(r.queuePage().start, 10);
  assert.equal(r.desk.get().shown.digest, 'waiting11');
  await r.switchTab('accepted');
  assert.equal(r.queuePage().total, 43);
  await r.movePage(1);
  await r.movePage(1);
  await r.movePage(1);
  await r.movePage(1);
  assert.equal(r.queuePage().rows.length, 3);
  await r.switchTab('waiting');
  assert.equal(r.queuePage().start, 10);
  await r.openEntry(r.desk.get().list[19]);
  await r.walk(1);
  assert.equal(r.queuePage().start, 20);
  assert.equal(r.desk.get().shown.digest, 'waiting21');
  await r.movePage(1);
  await r.movePage(1);
  assert.deepEqual(r.queuePage().rows, pictures('waiting', 42).slice(40));
  await r.movePage(1);
  assert.equal(r.desk.get().shown.digest, 'waiting41');
  await r.searchFor('42.png');
  assert.equal(r.queuePage().start, 0);
  assert.equal(r.desk.get().shown.digest, 'waiting42');
  await r.openDesk('accepted42');
  assert.equal(r.queuePage().start, 40);
  await r.movePage(-1);
  assert.equal(r.queuePage().start, 30);
});

test('仅在打开已通过和翻页时请求对应页，方向键跨页，切走后忽略迟到的响应', async t => {
  const r = await review(t, { pictures: pictures('waiting', 2), accepted_total: 43 });
  const requests = [];
  const late = Promise.withResolvers();
  t.mock.method(r.api, 'acceptedPage', async (page) => {
    requests.push(page);
    if (page === 2) return late.promise;
    return { pictures: approved.slice(page * 10, page * 10 + 10), offset: page * 10, total: 43, accepted_total: 43 };
  });
  await r.openDesk();
  assert.deepEqual(requests, []);
  await r.switchTab('accepted');
  assert.deepEqual(requests, [0]);
  await r.openEntry(approved[9]);
  assert.deepEqual(requests, [0]);
  await r.walk(1);
  assert.deepEqual(requests, [0, 1]);
  assert.equal(r.desk.get().shown.digest, 'accepted11');
  const pending = r.movePage(1);
  await r.switchTab('waiting');
  late.resolve({ pictures: approved.slice(20, 30), offset: 20, total: 43, accepted_total: 43 });
  await pending;
  assert.equal(r.desk.get().shown.digest, 'waiting1');
  assert.equal(r.queuePage().total, 2);
});

test('翻页失败后重试原来要看的页', async t => {
  const r = await review(t, { pictures: [], accepted_total: 43 });
  const requests = [];
  t.mock.method(r.api, 'acceptedPage', async page => {
    requests.push(page);
    if (requests.length === 2) throw new Error('暂时离线');
    return { pictures: approved.slice(page * 10, page * 10 + 10), offset: page * 10, total: 43, accepted_total: 43 };
  });
  await r.openDesk();
  await r.switchTab('accepted');
  await r.movePage(1);
  assert.equal(r.desk.get().pageProblem.message, '暂时离线');
  await r.desk.get().pageProblem.retry();
  assert.deepEqual(requests, [0, 1, 1]);
  assert.equal(r.desk.get().shown.digest, 'accepted11');
});

test('刷新审核页保留搜索、筛选、选中图和页码', async t => {
  const r = await review(t, { pictures: pictures('waiting', 32) });
  await r.openDesk();
  await r.filterBy({ ...r.desk.get().filters, state: 'untagged' });
  await r.searchFor('1');
  await r.movePage(1);
  const { shown, tab, group, filters, query } = r.desk.get();
  await r.openDesk(shown.digest, { tab, group, filters, query });
  assert.equal(r.desk.get().query, '1');
  assert.equal(r.desk.get().filters.state, 'untagged');
  assert.equal(r.desk.get().shown.digest, shown.digest);
  assert.equal(r.queuePage().start, 10);
});

test('已通过的图片按页读取，翻页期间和切图后不能退回旧图', async t => {
  const r = await review(t, { pictures: [], accepted_total: 43, focus_accepted: true });
  const next = Promise.withResolvers();
  t.mock.method(r.api, 'acceptedPage', async (page, query, focus) => {
    if (page === 1) return next.promise;
    assert.equal(focus, 'accepted5');
    return { pictures: approved.slice(0, 10), offset: 0, total: 43, accepted_total: 43 };
  });
  await r.openDesk('accepted5');
  const { shown } = r.desk.get();
  assert.equal(shown.digest, 'accepted5');
  const ask = r.reviewGuard(shown);
  assert.equal(ask(), true);
  r.askReason();
  r.pickReason('重复了');
  const reject = r.reviewGuard(shown, { reason: '重复了' });
  assert.equal(reject(), true);
  const moving = r.movePage(1);
  assert.equal(reject(), false);
  next.resolve({ pictures: approved.slice(10, 20), offset: 10, total: 43, accepted_total: 43 });
  await moving;
  assert.equal(r.desk.get().shown.digest, 'accepted11');
  assert.equal(ask(), false);
  assert.equal(reject(), false);
});

test('修复预览更新后不能按原来的按钮通过另一版修复图', async t => {
  const entry = { ...pictures('waiting', 1)[0], restored: 'first' };
  const r = await review(t, { pictures: [entry] });
  await r.openDesk();
  const { form, shown } = r.desk.get();
  const accept = r.reviewGuard(shown, { form, restored: shown.restored });
  assert.equal(accept(), true);
  r.markRestore(shown.digest, ['watermark'], 'second');
  assert.equal(accept(), false);
});
