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
  const reads = [];
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    if (path === 'inbox?review=true' || path.startsWith('inbox?review=true&focus=')) {
      reads.push(options.signal);
      return Response.json({ pictures: [first, picture('b')], ...inbox });
    }
    if (path === 'vocabulary') return Response.json({ series: [], tag: [] });
    requests.push({ path, ...options });
    return Response.json(await answer(requests.length, path));
  });
  const { desk, openDesk, readInbox, openEntry, entryWith, changeForm, acceptTogether, useReviewRefresh }
    = await page.load('admin/features/review/desk.ts');
  const { useAnalysis } = await page.load('admin/features/review/useAnalysis.ts');
  const { useSuggestions } = await page.load('admin/features/review/useSuggestions.ts');
  const { labelsIn } = await page.load('admin/labels.ts');
  const { isIn, doubtAbout, remarkOn } = await page.load('admin/features/review/opinion.ts');
  t.mock.timers.enable({ apis: ['setTimeout'] });
  Object.assign(window, { setTimeout, clearTimeout });
  return {
    requests, reads, saved, isIn, doubtAbout, remarkOn,
    load: page.load, show: page.show,
    current: desk.get,
    together: (entries) => act(() => acceptTogether(entries)),
    labels: () => labelsIn(desk.get().form),
    start: async (batch = false) => {
      if (batch) {
        await readInbox();
        return page.show(() => useSuggestions(useReviewRefresh(true, 'batch')));
      }
      await openDesk();
      return page.show(() => {
        const queue = useReviewRefresh();
        useSuggestions(queue);
        return useAnalysis(queue.state.shown?.digest);
      });
    },
    move: (digest) => act(() => openEntry(entryWith(digest))),
    edit: (change) => act(() => changeForm({ ...desk.get().form, ...change })),
    tick: (ms) => act(() => t.mock.timers.tick(ms)),
    leave: () => page.show(() => null),
  };
}

for (const batch of [false, true]) {
  const title = batch ? '批量页' : '逐张页';
  test(title + '空队列在图片页上传完成和撤销时立即更新，徽标与列表一致', async (t) => {
    const inbox = { pictures: [] };
    const r = await review(t, (_, path) => {
      if (path === 'inbox/undo') {
        inbox.pictures = [];
        return { removed: ['a'] };
      }
      return { waiting: inbox.pictures.length };
    }, undefined, inbox);
    const { reportUpload } = await r.load('admin/features/pictures/uploads.ts');
    const { message } = await r.load('admin/messages.ts');
    const { waiting } = await r.load('admin/data/status.ts');
    const ids = () => (batch ? r.current().entries : r.current().list).map((entry) => entry.digest);
    await r.start(batch);
    assert.deepEqual(ids(), []);
    inbox.pictures = [picture('a')];
    await act(() => reportUpload({ uploaded: [{ digest: 'a', added: true, undo_token: 'one' }], failed: 0 }));
    assert.deepEqual(ids(), ['a']);
    assert.equal(waiting.get(), 1);
    if (!batch) assert.equal(r.current().shown.digest, 'a');
    await act(message.get().buttons.find(({ label }) => label === '撤销').action);
    assert.deepEqual(ids(), []);
    assert.equal(r.current().shown, undefined);
    assert.equal(waiting.get(), 0);
    await r.tick(24_000);
    assert.deepEqual(r.requests.map(({ path }) => path), ['status', 'inbox/undo', 'status']);
    assert.equal(r.reads.length, 3);
  });

  test(title + '云端空队列仍轮询，其他管理员变更队列时才重读', async (t) => {
    const inbox = { pictures: [], inbox_revision: 'one' };
    const r = await review(t, () => ({ inbox_revision: inbox.inbox_revision, results: {} }), undefined, inbox);
    const { waiting } = await r.load('admin/data/status.ts');
    await r.start(batch);
    await r.tick(8000);
    assert.equal(r.reads.length, 1);
    inbox.inbox_revision = 'two';
    inbox.pictures = [picture('a')];
    await r.tick(8000);
    assert.equal(r.current().entries[0].digest, 'a');
    if (!batch) assert.equal(r.current().shown.digest, 'a');
    assert.equal(waiting.get(), 1);
    await r.tick(8000);
    assert.equal(r.reads.length, 2);
    inbox.inbox_revision = 'three';
    inbox.pictures = [{ ...picture('a'), state: 'accepted' }];
    await r.tick(8000);
    assert.equal(r.current().entries[0].state, 'accepted');
    assert.equal(r.current().shown, undefined);
    assert.equal(waiting.get(), 0);
    assert.equal(r.reads.length, 3);
    assert.ok(r.requests.every(({ path, method }) => path === 'model-review' && !method));
  });
}

test('首屏读取期间完成的上传也会刷新，撤销后丢弃迟到的队列和徽标', async (t) => {
  const inbox = { pictures: [] };
  const slowBadge = Promise.withResolvers();
  const r = await review(t, (n) => n === 2 ? slowBadge.promise : { waiting: inbox.pictures.length }, undefined, inbox);
  const { openDesk, useReviewRefresh } = await r.load('admin/features/review/desk.ts');
  const { useSuggestions } = await r.load('admin/features/review/useSuggestions.ts');
  const { notifyInboxChange, waiting } = await r.load('admin/data/status.ts');
  const { api } = await r.load('admin/data/api.ts');
  const loading = openDesk();
  inbox.pictures = [picture('a')];
  notifyInboxChange();
  await loading;
  await r.show(() => useSuggestions(useReviewRefresh()));
  assert.equal(r.current().shown.digest, 'a');
  assert.equal(waiting.get(), 1);

  const slowInbox = Promise.withResolvers();
  const read = t.mock.method(api, 'inbox', () => slowInbox.promise, { times: 1 });
  await act(notifyInboxChange);
  await act(notifyInboxChange);
  assert.equal(read.mock.calls[0].arguments[0].aborted, true);
  await act(async () => {
    slowInbox.resolve({ pictures: [picture('a'), picture('b')] });
    slowBadge.resolve({ waiting: 2 });
  });
  assert.deepEqual(r.current().list.map(({ digest }) => digest), ['a']);
  assert.equal(waiting.get(), 1);
});

test('迟到的建议会让搜索和筛选从零命中变为一张，正在编辑的图片、草稿和焦点保留到切图', async (t) => {
  const advice = { ...model, name: '挥手问好', version: 'v1' };
  const status = { inbox_revision: 'one', results: { a: advice } };
  const r = await review(t, () => status, undefined, { inbox_revision: 'one' });
  const { searchFor, filterBy, batchEntries } = await r.load('admin/features/review/desk.ts');
  await r.start();
  await act(() => filterBy({ ...r.current().filters, tag: '开心' }));
  const search = { id: 'search', closest: () => null };
  document.activeElement = search;
  await act(() => searchFor('问好'));
  assert.deepEqual(r.current().list, []);
  await r.tick(8000);
  assert.equal(document.activeElement, search);
  assert.deepEqual(r.current().list.map(({ digest }) => digest), ['a']);
  assert.equal(r.current().shown.digest, 'a');
  assert.equal(r.labels().name, '挥手问好');

  const editor = { id: 'picture-name', closest: (selector) => selector === '.label-editor' ? editor : null };
  document.activeElement = editor;
  await r.edit({ name: '正在写' });
  const { formNumber } = r.current();
  const draft = r.saved.get('naiwa:v1:a');
  status.results = { a: { ...advice, name: '新建议' }, b: advice };
  await r.tick(8000);
  assert.equal(document.activeElement, editor);
  assert.equal(r.current().formNumber, formNumber);
  assert.equal(r.current().shown.digest, 'a');
  assert.equal(r.labels().name, '正在写');
  assert.equal(r.saved.get('naiwa:v1:a'), draft);
  assert.deepEqual(batchEntries().map(({ digest }) => digest), ['b']);
  await r.move('b');
  assert.deepEqual(r.current().list.map(({ digest }) => digest), ['b']);
  assert.equal(r.current().query, '问好');
  assert.equal(r.current().filters.tag, '开心');
  assert.equal(r.reads.length, 1);
});

test('按住通过期间切图、修改建议都要重新确认。重复键不覆盖最初的操作，取消后能正常激活', async (t) => {
  const r = await review(t, () => ({ status: 'imported', id: 1 }), undefined, {});
  const { desk, openDesk, reviewGuard, accept, applySuggestions } = await r.load('admin/features/review/desk.ts');
  const { PressButton } = await r.load('admin/components/PressButton.tsx');
  const { message, dismiss } = await r.load('admin/messages.ts');
  await openDesk();
  // 在同一个组件内保留按下时的 ref，切图后使用新一轮渲染的点击事件。
  const button = await r.show(() => {
    const { shown, form } = desk.use();
    return PressButton({ onPress: accept, canPress: reviewGuard(shown, { form }) }).props;
  });
  const click = (pointerType = '') => act(() => button().onClick({
    detail: pointerType ? 1 : 0, nativeEvent: { pointerType },
  }));
  const pointer = { isPrimary: true, button: 0, pointerType: 'touch' };
  button().onPointerDown(pointer);
  await r.move('b');
  await click('touch');
  assert.deepEqual(r.requests, []);
  assert.match(message.get().text, /重新确认/);
  dismiss();

  button().onKeyDown({ key: ' ' });
  const advice = { ...model, name: '新建议', version: 'v1' };
  await act(() => applySuggestions({ results: { b: advice } }));
  let blocked = false;
  button().onKeyDown({ key: ' ', repeat: true, preventDefault: () => { blocked = true; } });
  assert.ok(blocked);
  button().onKeyUp({ key: ' ' });
  await click();
  assert.deepEqual(r.requests, []);
  assert.match(message.get().text, /重新确认/);

  button().onPointerDown(pointer);
  button().onPointerCancel(pointer);
  await click('touch');
  assert.deepEqual(r.requests, []);
  button().onKeyDown({ key: ' ' });
  button().onBlur({});
  blocked = false;
  button().onKeyUp({ key: ' ', preventDefault: () => { blocked = true; } });
  assert.ok(blocked);
  button().onKeyDown({ key: ' ' });
  button().onKeyUp({ key: ' ' }); // 模拟本次空格未触发 click
  await r.tick(0);
  button().onKeyDown({ key: 'Enter', preventDefault: () => assert.fail('不应锁住下一次按键') });
  await click();
  assert.deepEqual(r.requests.map(({ path }) => path), ['inbox/b/accept']);
  assert.deepEqual(JSON.parse(r.requests[0].body), { name: advice.name, series: advice.series, tag: advice.tag });
  await r.move('a');
  await click(); // 无障碍工具直接激活
  assert.deepEqual(r.requests.map(({ path }) => path), ['inbox/b/accept', 'inbox/a/accept']);
});

test('审核核对已显示的标注和最新待审状态。退回对照图和确认原因分别核对原目标', async (t) => {
  const a = { ...picture('a'), twin: 'b' };
  const inbox = { pictures: [a, picture('b')] };
  const r = await review(t, () => assert.fail('只核对，不应写入'), a, inbox);
  const { openDesk, readInbox, reviewGuard, askReason, pickReason, stopAsking } =
    await r.load('admin/features/review/desk.ts');
  await openDesk('a');
  const { shown, form } = r.current();
  const approve = reviewGuard(shown, { form });
  const twin = reviewGuard(shown, { twin: 'b' });
  assert.ok(approve() && twin());
  inbox.pictures = [a];
  await readInbox();
  assert.equal(twin(), false);
  assert.equal(approve(), true);
  for (const change of [{ name: '新名称' }, { series: { text: '新合集' } }, { tags: { chosen: [], text: '新标签' } }]) {
    await r.edit(change);
    assert.equal(approve(), false);
    await r.edit(form);
  }
  askReason();
  pickReason('重复了');
  const reject = reviewGuard(shown, { reason: '重复了' });
  assert.ok(reject());
  pickReason('不合适');
  assert.equal(reject(), false);
  document.getElementById = () => null;
  stopAsking();
  inbox.pictures = [{ ...a, state: 'accepted' }];
  await readInbox();
  assert.equal(r.current().shown.digest, 'a');
  assert.equal(approve(), false);
  assert.deepEqual(r.requests, []);
});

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

for (const view of ['single', 'batch']) {
  const title = view === 'batch' ? '批量页' : '逐张页';
  test(title + '轻量扫描开启时，上传和撤销仍可更新空队列，并保留筛选和优先顺序', async (t) => {
    const inbox = { pictures: [], light: true };
    const r = await review(t, (_, path) => {
      assert.equal(path, 'status');
      return { waiting: inbox.pictures.length };
    }, undefined, inbox);
    const { openDesk, readInbox, useReviewRefresh, searchFor } = await r.load('admin/features/review/desk.ts');
    const { notifyInboxChange, waiting } = await r.load('admin/data/status.ts');
    const ids = () => (view === 'batch' ? r.current().entries : r.current().list).map(row => row.digest);
    if (view === 'batch') await readInbox();
    else {
      await openDesk();
      await searchFor('.png');
    }
    await r.show(() => useReviewRefresh(true, view));
    assert.deepEqual(ids(), []);
    inbox.pictures = [picture('a'), { ...picture('b'), model: { ...model, answer: 'no' } }];
    await act(notifyInboxChange);
    assert.equal(waiting.get(), 2);
    assert.deepEqual(ids(), view === 'batch' ? ['a', 'b'] : ['b', 'a']);
    if (view === 'single') {
      assert.equal(r.current().query, '.png');
      assert.equal(r.current().shown.digest, 'b');
    }
    inbox.pictures = [];
    await act(notifyInboxChange);
    assert.deepEqual(ids(), []);
    assert.equal(r.current().shown, undefined);
    assert.equal(waiting.get(), 0);
    assert.equal(r.reads.length, 3);
  });
}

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
  assert.equal(r.doubtAbout(shown).note, '模型说不准');
  assert.equal(r.remarkOn(shown), '模型说不准');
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
  await r.move('a'); // 存疑优先时，已有肯定结果的图片排在未扫描图片之后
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
  const { ReviewForm, ReviewRestore } = await r.load('admin/features/review/ReviewForm.tsx');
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
      const control = renderToStaticMarkup(createElement(ReviewRestore, { entry }));
      assert.equal(control.includes('去水印高清'), local);
      if (entry.restore_issues) assert.match(html, /疑似水印/);
    }
  }
});
