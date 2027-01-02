import assert from 'node:assert/strict';
import test from 'node:test';
import { openPage } from './page.mjs';

const gif = { name: '测试.gif', state: 'waiting', digest: 'a', media_type: 'gif' };
const photo = { name: '静态.jpg', state: 'waiting', digest: 'b', media_type: 'static' };

// 从实际审核台发起操作，检查交给后台的摘要、标注和退回凭据。
async function review(t, entries, respond) {
  const page = await openPage(t);
  globalThis.document = { createElement: () => ({}), querySelector: () => null, querySelectorAll: () => [] };
  globalThis.Image = class { async decode() {} };
  Object.assign(window, { clearTimeout, setTimeout: () => 0 });
  const storage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true, value: { getItem: () => null, removeItem: () => {} },
  });
  t.after(() => {
    delete globalThis.Image;
    delete globalThis.document;
    if (storage) Object.defineProperty(globalThis, 'localStorage', storage);
    else delete globalThis.localStorage;
  });
  t.mock.method(globalThis, 'fetch', async (path, options) => {
    if (path === 'inbox' && !options.method) return Response.json({ pictures: entries, folder: 'test' });
    if (path === 'vocabulary') return Response.json({ tag: [], series: [] });
    return respond(path, options.body && JSON.parse(options.body));
  });
  const desk = await page.load('admin/features/review/desk.ts');
  const { message, dismiss } = await page.load('admin/messages.ts');
  const { api, NoConnection } = await page.load('admin/data/api.ts');
  await desk.openDesk(entries[0]?.digest);
  const press = async (label = '撤销') => {
    const button = message.get().buttons.find((item) => item.label === label);
    assert.ok(button, message.get().text);
    dismiss();
    await button.action();
  };
  return { ...desk, message, press, api, NoConnection };
}

test('待审文件纠正后缀后重读预览，保留人工标注，旧按钮不能提交', async t => {
  const entry = { ...gif, name: '错误.jpg' };
  const r = await review(t, [entry], () => assert.fail('不应写入'));
  const { shown, form, images } = r.desk.get();
  r.changeForm({ ...form, name: '人工标注' });
  const oldPress = r.reviewGuard(shown, { form: r.desk.get().form });
  assert.equal(oldPress(), true);
  entry.name = '正确.gif';
  await r.readInbox();
  assert.equal(oldPress(), false);
  await r.openEntry(r.entryWith(entry.digest));
  const current = r.desk.get();
  assert.equal(current.images[0].src, images[0].src);
  assert.notEqual(current.images[0], images[0]);
  assert.equal(current.images[0].alt, '正确.gif');
  assert.equal(current.form.name, '人工标注');
  assert.equal(oldPress(), false);
  assert.equal(r.reviewGuard(current.shown, { form: current.form })(), true);
});

test('撤销通过时跳过同编号已被替换、改名、改标签或下架的 GIF，未改动的可以撤销', async t => {
  const changes = [{ digest: 'jpeg' }, { name: '新名称' }, { tag: ['新标签'] }, { series: '新合集' }, { deleted: true }, {}];
  const entry = { ...gif };
  let current;
  const writes = [];
  const r = await review(t, [entry], (path, body) => {
    if (path === 'inbox/a/accept') {
      entry.state = 'accepted';
      current = { ...body, id: 3, digest: 'a', deleted: false };
      return Response.json({ status: 'imported', id: 3 });
    }
    if (path === 'library') return Response.json({ items: [current], trash: [] });
    writes.push([path, body]);
    return Response.json({});
  });
  for (const change of changes) {
    entry.state = 'waiting';
    await r.openDesk('a');
    await r.accept();
    Object.assign(current, change);
    await r.press();
    if (Object.keys(change).length) {
      assert.equal(writes.length, 0);
      assert.match(r.message.get().text, /未撤销/);
    }
  }
  assert.deepEqual(writes, [['batch', { action: 'trash', rows: [
    { id: 3, digest: 'a', previous: { name: '测试', tag: [], series: null } },
  ] }]]);
});

test('采用修复图后撤销必须匹配已收录的 PNG 摘要', async t => {
  const entry = { ...photo };
  const writes = [];
  const r = await review(t, [entry], (path, body) => {
    if (path === 'inbox/b/accept?restored=png') {
      entry.state = 'accepted';
      return Response.json({ status: 'imported', id: 9 });
    }
    if (path === 'library') return Response.json({
      items: [{ id: 9, digest: 'png', name: '静态', tag: [], series: null }], trash: [],
    });
    writes.push([path, body]);
    return Response.json({});
  });
  await r.accept('png');
  await r.press();
  assert.deepEqual(writes, [['batch', { action: 'trash', rows: [
    { id: 9, digest: 'png', previous: { name: '静态', tag: [], series: null } },
  ] }]]);
});

test('一起通过撤销时只下架未变的图片，使用本轮提交时的模型标注', async t => {
  const model = { answer: 'yes', tag: ['微笑'], series: '测试' };
  const entries = ['a', 'b'].map(digest => ({ ...photo, digest, model }));
  const writes = [];
  const items = [];
  const r = await review(t, entries, (path, body) => {
    if (path.startsWith('inbox/')) {
      const id = items.length + 1;
      const entry = entries[id - 1];
      entry.state = 'accepted';
      items.push({ ...body, id, digest: entry.digest });
      return Response.json({ status: 'imported', id });
    }
    if (path === 'library') return Response.json({ items, trash: [] });
    writes.push([path, body]);
    return Response.json({});
  });
  await r.acceptTogether(r.desk.get().list);
  items[0].digest = 'new';
  await r.press();
  assert.deepEqual(writes, [['batch', { action: 'trash', rows: [
    { id: 2, digest: 'b', previous: { name: '静态', tag: ['微笑'], series: '测试' } },
  ] }]]);
  assert.match(r.message.get().text, /1 张已下架.*1 张.*未撤销/);
});

for (const twin of [false, true]) {
  test(twin ? '退回对照图后凭本轮凭据撤销，再次打开原图' : 'GIF 再次因同一原因被退回时，旧撤销不会改动新决定', async t => {
    const target = twin ? { ...photo, digest: 'c' } : { ...gif };
    const entries = twin ? [{ ...photo, twin: target.digest }, target] : [target];
    const reason = twin ? '重复了' : '不合适';
    const calls = [];
    const r = await review(t, entries, (path, body) => {
      calls.push([path, body]);
      if (body.reason) {
        target.state = 'rejected';
        if (twin) delete entries[0].twin;
        return Response.json({ undo_token: '本轮凭据' });
      }
      if (!twin) return Response.json({ detail: '退回状态已改变' }, { status: 409 });
      target.state = 'waiting';
      return Response.json({});
    });
    if (twin) await r.rejectTwin();
    else {
      r.pickReason(reason);
      await r.reject();
    }
    if (twin) {
      await r.press();
      assert.equal(r.desk.get().shown.digest, 'b');
    } else {
      await assert.rejects(r.press(), /退回状态已改变/);
      assert.equal(target.state, 'rejected');
    }
    assert.deepEqual(calls, [
      ['inbox/' + target.digest, { reason, waiting_only: true }],
      ['inbox/' + target.digest, { reason: null, expected_reason: reason, undo_token: '本轮凭据' }],
    ]);
  });
}

test('文件夹上传中断和重试后保留所有逐文件错误，成功项仍可撤销', async t => {
  const r = await review(t, [], () => assert.fail('不应请求其他接口'));
  const bad = Array.from({ length: 5 }, (_, i) => new File(['GIF89a'], i + '.gif'));
  const ok = new File(['GIF89a'], 'ok.gif');
  let online = false;
  t.mock.method(r.api, 'addToInbox', async file => {
    if (file !== ok) throw new Error(file.name + ' 缺少尾帧');
    if (!online) throw new r.NoConnection();
    return { added: true, state: 'waiting', digest: 'a', undo_token: '本批凭据' };
  });
  const failures = bad.map(({ name }) => ({ name, reason: name + ' 缺少尾帧' }));
  await r.takeFiles({ files: [...bad, ok], folders: 0 });
  assert.deepEqual(r.message.get().failures, failures);
  online = true;
  await r.press('再试一次');
  assert.deepEqual(r.message.get().failures, failures);
  assert.equal(r.message.get().buttons[0].label, '撤销');
});
