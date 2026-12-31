import assert from 'node:assert/strict';
import test from 'node:test';
import { act, createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { openPage } from './page.mjs';

const model = { answer: 'yes', series: '日常', tag: ['开心', '挥手'] };
const ready = { status: 'ready', model, twin: 'b' };
const picture = (digest) => ({
  digest, name: digest + '.png', state: 'waiting', model: null, similar: null, twin: null,
});

// 用真的审核台和请求封装，只替换图片、浏览器存储和后台。
async function review(t, answer, first = picture('a'), inbox = { allow_local_analysis: true }) {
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
    if (path === 'inbox') return Response.json({ pictures: [first, picture('b')], ...inbox });
    if (path === 'vocabulary') return Response.json({ series: [], tag: [] });
    requests.push({ path, ...options });
    return Response.json(await answer(requests.length));
  });
  const { desk, openDesk, openEntry, entryWith, changeForm, acceptTogether } = await page.load('admin/features/review/desk.ts');
  const { useAnalysis } = await page.load('admin/features/review/useAnalysis.ts');
  const { useSuggestions } = await page.load('admin/features/review/useSuggestions.ts');
  const { labelsIn } = await page.load('admin/labels.ts');
  const { isIn, doubtAbout, remarkOn } = await page.load('admin/features/review/opinion.ts');
  t.mock.timers.enable({ apis: ['setTimeout'] });
  Object.assign(window, { setTimeout, clearTimeout });
  return {
    requests, saved, isIn, doubtAbout, remarkOn,
    load: page.load, show: page.show,
    current: desk.get,
    together: (entries) => act(() => acceptTogether(entries)),
    labels: () => labelsIn(desk.get().form),
    start: async () => {
      await openDesk();
      return page.show(() => {
        useSuggestions(true);
        return useAnalysis(desk.use().shown.digest);
      });
    },
    move: (digest) => act(() => openEntry(entryWith(digest))),
    edit: (change) => act(() => changeForm({ ...desk.get().form, ...change })),
    tick: (ms) => act(() => t.mock.timers.tick(ms)),
    leave: () => page.show(() => null),
  };
}

test('云端审核不启动推理，延迟回传只更新未改过的表单，保存清空和输入中的内容', async (t) => {
  const advice = { ...model, name: '挥手问好', version: 'v1' };
  const response = { results: { a: advice, b: advice }, jobs: {}, operator: true, connected: true };
  const r = await review(t, () => response, picture('a'), { inbox_revision: 'cloud-1' });
  await r.start();
  await r.tick(150);
  assert.deepEqual(r.requests, []);
  await r.tick(8000);
  assert.deepEqual(r.labels(), { name: '挥手问好', tag: advice.tag, series: advice.series });
  assert.equal(r.saved.size, 0);
  assert.ok(!r.isIn('clear', r.current().shown));
  await r.edit({ name: '', tags: { chosen: [], text: '' }, series: { chosen: null, text: '' } });
  await r.move('b');
  await r.edit({ tags: { chosen: [], text: '正在输入' } });
  response.results = {
    a: { ...advice, name: '另一轮', answer: 'no' },
    b: { ...advice, tag: ['新建议'] },
  };
  await r.tick(8000);
  assert.equal(r.current().form.tags.text, '正在输入');
  await r.move('a');
  assert.deepEqual(r.labels(), { name: null, tag: [], series: null });
  assert.equal(r.current().shown.suggestion.name, '另一轮');
  assert.equal(r.doubtAbout(r.current().shown), null);
  assert.deepEqual(r.requests.map(({ path, method }) => [path, method ?? 'GET']),
    [['model-review', 'GET'], ['model-review', 'GET']]);
});

test('模型未运行前手动清空的草稿跨页面保留，原表单为空也一样', async (t) => {
  const first = { ...picture('a'), name: '0001.png' };
  const r = await review(t, () => assert.fail('不应触发任务'), first, { inbox_revision: 'cloud-1' });
  await r.start();
  await r.edit({ name: '先写' });
  await r.edit({ name: '' });
  await r.leave();
  first.suggestion = { ...model, name: '后到的结果', version: 'v2' };
  await r.start();
  await r.move(first.digest);
  assert.equal(r.current().shown.suggestion.name, '后到的结果');
  assert.deepEqual(r.labels(), { name: null, tag: [], series: null });
});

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
  assert.equal(images[1].src, 'inbox/b/image');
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
  assert.equal(r.doubtAbout(r.current().shown).note, '模型说不准');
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

test('未配置模型时不请求分析或复检，可按人工修改的标注直接通过原图', async (t) => {
  const first = picture('a');
  const r = await review(t, () => {
    first.state = 'accepted';
    return { status: 'imported', id: 7 };
  }, first, {});
  const { accept } = await r.load('admin/features/review/desk.ts');
  await r.start();
  await r.tick(30_000);
  assert.deepEqual(r.requests, []);
  await r.edit({ name: '手工填写' });
  await act(() => accept());
  assert.deepEqual(r.requests.map(({ path, method }) => [path, method]), [['inbox/a/accept', 'POST']]);
  assert.deepEqual(JSON.parse(r.requests[0].body), { name: '手工填写', series: null, tag: [] });
  assert.equal(r.current().shown.digest, 'b');
});

test('识别失败且原图疑似有水印时，仍可人工通过，无需修复', async (t) => {
  const first = { ...picture('a'), restore_issues: ['watermark'] };
  const r = await review(t, (n) => {
    if (n === 1) throw new Error('模型不可用');
    first.state = 'accepted';
    return { status: 'imported', id: 8 };
  }, first);
  const { accept } = await r.load('admin/features/review/desk.ts');
  const notice = await r.start();
  await r.tick(150);
  assert.match(notice(), /手动审核/);
  await act(() => accept());
  assert.deepEqual(r.requests.map(({ path }) => path), ['inbox/a/analyze', 'inbox/a/accept']);
  assert.equal(r.current().shown.digest, 'b');
});

test('确认本地后台后才查询自动修复进度，云端审核不调用修复模型', async (t) => {
  const r = await review(t, (n) => [
    { waiting: 2, temporary: false, cloud: true },
    { waiting: 2, temporary: false },
    { state: 'idle' },
  ][n - 1]);
  const { canRestore, readStatus } = await r.load('admin/data/status.ts');
  const { useRestoreJob } = await r.load('admin/features/review/RestoreBatch.tsx');
  const batch = await r.show(useRestoreJob);
  await r.tick(0);
  assert.deepEqual(r.requests, []);
  await act(readStatus);
  await r.tick(30_000);
  assert.equal(canRestore.get(), false);
  assert.equal(batch().job, undefined);
  assert.deepEqual(r.requests.map(({ path }) => path), ['status']);
  await act(readStatus);
  await r.tick(0);
  assert.equal(canRestore.get(), true);
  assert.equal(batch().job.state, 'idle');
  assert.deepEqual(r.requests.map(({ path }) => path), ['status', 'status', 'inbox/restore-jobs']);
});

test('没有检测结果或原图有警告时通过按钮仍可用，云端隐藏修复按钮', async (t) => {
  const r = await review(t, () => assert.fail('渲染不应发起推理'), picture('a'), {});
  const { desk, openDesk } = await r.load('admin/features/review/desk.ts');
  const { canRestore } = await r.load('admin/data/status.ts');
  const { ReviewForm } = await r.load('admin/features/review/ReviewForm.tsx');
  await openDesk();
  for (const store of [desk, canRestore]) t.mock.method(store, 'use', store.get);
  const choices = { tag: [], series: [] };
  for (const local of [false, true]) {
    canRestore.set(local);
    for (const entry of [picture('a'), { ...picture('a'), restore_issues: ['watermark'], model: { ...model, answer: 'no' } }]) {
      const html = renderToStaticMarkup(createElement(ReviewForm, { entry, choices }));
      const button = html.match(/<button[^>]*id="accept"[^>]*>/)?.[0];
      assert.ok(button);
      assert.doesNotMatch(button, /disabled/);
      assert.equal(html.includes('去水印高清'), local);
      if (entry.restore_issues) assert.match(html, /疑似水印/);
    }
  }
});
