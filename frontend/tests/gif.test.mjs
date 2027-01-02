import assert from 'node:assert/strict';
import test from 'node:test';
import { act } from 'react';
import { useSearchParams } from 'react-router-dom';
import detail from '../../docs/mock/detail.json' with { type: 'json' };
import { openPage } from './page.mjs';

const gif = { media_type: 'gif', animated: true, frame_count: 2, duration_ms: 160 };

test('从详情返回分类时更新话题和合集的封面版本与 GIF 标识，迟到的分类也不能覆盖', async t => {
  const page = await openPage(t);
  const { useCategories } = await page.load('data/categories.ts');
  const { usePicture } = await page.load('data/pictures.ts');
  const { api } = await page.load('data/api.ts');
  const old = '1'.repeat(32);
  const fresh = '2'.repeat(32);
  const newest = '3'.repeat(32);
  const later = Promise.withResolvers();
  function categories(revision) {
    const topic = { name: '测试', count: 2, covers: [1], cover_revisions: { 1: revision } };
    return Response.json({ tags: [topic], series: [{ ...topic, covers: [1, 2], gif_ids: [2],
      cover_revisions: { 1: revision, 2: old } }] });
  }
  let count = 0;
  t.mock.method(globalThis, 'fetch', async url => {
    if (url.endsWith('/categories')) {
      if (++count === 1) return categories(old);
      return count === 2 ? later.promise : categories(newest);
    }
    return Response.json({ data: { ...detail.data, id: 1, ...gif, media_revision: fresh }, liked_ids: [] });
  });
  const first = await page.show(useCategories);
  assert.ok(api.cover(first().topics[0], 0).endsWith('&revision=' + old));
  await act(() => first().retry());
  await page.show(() => usePicture(1));
  const returned = await page.show(useCategories);
  function verify() {
    for (const category of [returned().topics[0], returned().collections[0]]) {
      assert.ok(api.cover(category, 0).endsWith('&revision=' + fresh));
      assert.ok(category.gif_ids.includes(1));
    }
    assert.ok(returned().collections[0].gif_ids.includes(2));
    assert.ok(api.cover(returned().collections[0], 1).endsWith('&revision=' + old));
  }
  verify();
  await act(() => later.resolve(categories(old)));
  verify();
  assert.equal(count, 2);
  await act(() => returned().retry());
  assert.ok(api.cover(returned().topics[0], 0).endsWith('&revision=' + newest));
  assert.deepEqual(returned().collections[0].gif_ids, [2]);
});

test('GIF 只换内容时，新列表、封面和原图一起更新，旧记录仍绑定旧版本', async t => {
  const page = await openPage(t);
  const { usePicture, allPictures, usePictures } = await page.load('data/pictures.ts');
  const { api } = await page.load('data/api.ts');
  const first = { ...detail.data, id: 1, ...gif, media_revision: '1'.repeat(32) };
  const next = { ...first, media_revision: '2'.repeat(32) };
  const confirm = Promise.withResolvers();
  let count = 0;
  t.mock.method(globalThis, 'fetch', async url => {
    if (url.endsWith('/memes/1')) {
      if (++count === 1) return Response.json({ data: first, liked_ids: [] });
      return confirm.promise;
    }
    const more = url.includes('cursor=');
    return Response.json({ data: [more ? next : { ...first, id: 2 }], total: 2, liked_ids: [],
      next_cursor: more ? null : 'more' });
  });
  const shown = await page.show(() => ({ ...usePicture(1), list: usePictures(allPictures({}, 1)) }));
  const old = shown().picture.record;
  const url = (size, revision) => '/api/v1/memes/1/image?size=' + size + '&revision=' + revision;
  assert.equal(shown().confirmed, true);
  await act(() => shown().list.loadMore());
  const record = shown().list.pictures[1].record;
  assert.deepEqual(record, next);
  assert.equal(shown().confirmed, false);
  for (const size of [320, 640, 'original']) {
    assert.equal(api.image(old, size), url(size, first.media_revision));
    assert.equal(api.image(record, size), url(size, next.media_revision));
  }
  const covers = { covers: [1, 2], cover_revisions: { 1: first.media_revision } };
  assert.equal(api.cover(covers, 0), url(320, first.media_revision));
  assert.equal(api.cover(covers, 1), '/api/v1/memes/2/image?size=320');
  assert.equal(api.cover(covers, 2), undefined);
  await act(() => confirm.resolve(Response.json({ data: next, liked_ids: [] })));
  assert.equal(shown().picture.record, record);
  assert.equal(shown().confirmed, true);
  assert.equal(count, 2);
});

test('加载静态原图时换成 GIF，复查保留封面且只发一次，旧列表不能改回原版本', async t => {
  const page = await openPage(t);
  const { usePicture, allPictures, usePictures } = await page.load('data/pictures.ts');
  const { api } = await page.load('data/api.ts');
  const first = { ...detail.data, id: 1, media_revision: '1'.repeat(32) };
  const next = { ...first, ...gif, media_revision: '2'.repeat(32) };
  const old = Promise.withResolvers();
  const changed = Promise.withResolvers();
  let count = 0;
  t.mock.method(globalThis, 'fetch', async url => {
    if (!url.endsWith('/memes/1')) return old.promise;
    if (++count === 1) return Response.json({ data: first, liked_ids: [] });
    return changed.promise;
  });
  const shown = await page.show(() => ({ list: usePictures(allPictures()), ...usePicture(1) }));
  const before = shown();
  await act(() => {
    before.recheckMedia();
    before.recheckMedia();
  });
  assert.equal(count, 2);
  assert.equal(shown().picture, before.picture);
  await act(() => changed.resolve(Response.json({ data: next, liked_ids: [] })));
  await act(() => old.resolve(Response.json({ data: [first], liked_ids: [], total: 1, next_cursor: null })));
  assert.equal(shown().confirmed, true);
  assert.deepEqual(shown().picture.record, next);
  assert.equal(shown().list.pictures[0], shown().picture);
  assert.ok(api.image(before.picture.record).endsWith('&revision=' + first.media_revision));
  assert.ok(api.image(shown().picture.record).endsWith('&revision=' + next.media_revision));
  await act(() => {
    before.recheckMedia();
    shown().recheckMedia();
  });
  assert.equal(count, 2);
});

test('复查断网或版本未变时保留可重试的详情，下架后隐藏，不自动重试', async t => {
  const page = await openPage(t);
  const { usePicture } = await page.load('data/pictures.ts');
  const data = { ...detail.data, ...gif, id: 1, media_revision: '1'.repeat(32) };
  const replies = [
    Response.json({ data, liked_ids: [] }),
    new Response(null, { status: 503 }),
    Response.json({ data, liked_ids: [] }),
    Response.json({ error: { code: 'NOT_FOUND' } }, { status: 404 }),
  ];
  const fetch = t.mock.method(globalThis, 'fetch', async () => replies.shift());
  const shown = await page.show(() => usePicture(1));
  const picture = shown().picture;
  for (const manual of [false, true]) {
    await act(() => shown().recheckMedia(manual));
    await act(() => shown().recheckMedia());
    assert.equal(shown().picture, picture);
    assert.equal(shown().hasFailed, false);
    assert.equal(shown().confirmed, true);
    assert.equal(fetch.mock.callCount(), manual ? 3 : 2);
  }
  await act(() => shown().recheckMedia(true));
  assert.equal(shown().isMissing, true);
  assert.equal(shown().confirmed, false);
  assert.equal(shown().picture, undefined);
  assert.equal(fetch.mock.callCount(), 4);
});

test('迟到的复查 404 不能盖过新列表中重新上架的图片', async t => {
  const page = await openPage(t);
  const { usePicture, usePictures, allPictures } = await page.load('data/pictures.ts');
  const old = { ...detail.data, id: 1, media_revision: '1'.repeat(32) };
  const fresh = { ...old, ...gif, media_revision: '2'.repeat(32) };
  const wait = Promise.withResolvers();
  let count = 0;
  t.mock.method(globalThis, 'fetch', async url => {
    if (url.endsWith('/memes/1')) {
      if (++count === 2) return wait.promise;
      return Response.json({ data: count === 1 ? old : fresh, liked_ids: [] });
    }
    const more = url.includes('cursor=');
    return Response.json({ data: [more ? fresh : { ...old, id: 2 }], total: 2, liked_ids: [],
      next_cursor: more ? null : 'more' });
  });
  const shown = await page.show(() => ({ ...usePicture(1), list: usePictures(allPictures({}, 1)) }));
  await act(() => shown().recheckMedia());
  await act(() => shown().list.loadMore());
  assert.deepEqual(shown().picture.record, fresh);
  assert.equal(shown().confirmed, false);
  await act(() => wait.resolve(Response.json({ error: { code: 'NOT_FOUND' } }, { status: 404 })));
  assert.equal(shown().isMissing, false);
  assert.deepEqual(shown().picture.record, fresh);
  assert.equal(shown().confirmed, true);
  assert.equal(count, 3);
});

test('切换格式和搜索都从接口筛选，回到已取过的格式时从第一页开始', async (t) => {
  const page = await openPage(t);
  const { allPictures, usePictures } = await page.load('data/pictures.ts');
  const { mediaTypeOf } = await page.load('components/MediaFilter.tsx');
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url) => {
    const params = new URL(url, 'http://127.0.0.1').searchParams;
    const type = params.get('media_type');
    const cursor = params.get('cursor');
    calls.push([type, cursor, params.get('q'), params.get('tag')]);
    const record = { ...detail.data, id: cursor ? 2 : 1, ...(type === 'gif' && gif) };
    return Response.json({ data: [record], total: 2, next_cursor: cursor ? null : 'more', liked_ids: [1] });
  });
  const shown = await page.show(() => {
    const [params, change] = useSearchParams();
    const source = allPictures({ q: '春天', tag: ['田野'], media_type: mediaTypeOf(params) }, 1);
    return { ...usePictures(source), select: (value) => change({ media_type: value }, { replace: true }) };
  });
  assert.doesNotMatch(shown().pictures[0].label, /GIF/);
  await act(() => shown().select('gif'));
  assert.match(shown().pictures[0].label, /GIF.*已点赞/);
  await act(() => shown().loadMore());
  assert.equal(shown().pictures.length, 2);
  await act(() => shown().select('static'));
  assert.doesNotMatch(shown().pictures[0].label, /GIF/);
  await act(() => shown().select('gif'));
  assert.equal(shown().pictures.length, 1);
  assert.deepEqual(calls, [
    [null, null], ['gif', null], ['gif', 'more'], ['static', null], ['gif', null],
  ].map((params) => [...params, '春天', '田野']));
});

test('详情刷新时同一编号和尺寸的静态图、单帧 GIF 和动图不能共用旧标识', async (t) => {
  const page = await openPage(t);
  const { usePicture } = await page.load('data/pictures.ts');
  const { api } = await page.load('data/api.ts');
  let media = {};
  t.mock.method(globalThis, 'fetch', async () => Response.json({
    data: { ...detail.data, id: 1, ...media }, liked_ids: [],
  }));
  const shown = await page.show(() => usePicture(1));
  const urls = () => [320, 640, 'original'].map(size => api.image(1, size));
  let before = urls();
  assert.deepEqual(before, [320, 640, 'original'].map(size => '/api/v1/memes/1/image?size=' + size));
  for (media of [{ ...gif, animated: false, frame_count: 1, duration_ms: 0 }, gif, { ...gif, duration_ms: 180 }]) {
    await act(() => shown().retry());
    assert.deepEqual(shown().picture.record, { ...detail.data, id: 1, ...media });
    assert.match(shown().picture.label, /GIF/);
    assert.ok(urls().every((url, index) => url !== before[index]));
    assert.equal(api.image(1, 'original', true), '/api/v1/memes/1/image?size=original&download=true');
    before = urls();
    await act(() => shown().retry());
    assert.deepEqual(urls(), before);
  }
});

test('较早发出的全部图片请求不能覆盖新详情的格式和点赞', async (t) => {
  const page = await openPage(t);
  const { allPictures, usePictures, usePicture } = await page.load('data/pictures.ts');
  const old = Promise.withResolvers();
  const data = { ...detail.data, id: 1 };
  t.mock.method(globalThis, 'fetch', async url => url.endsWith('/memes/1')
    ? Response.json({ data: { ...data, ...gif, likes: 12 }, liked_ids: [1] })
    : old.promise);
  const shown = await page.show(() => ({ list: usePictures(allPictures()), ...usePicture(1) }));
  assert.equal(shown().confirmed, true);
  await act(() => old.resolve(Response.json({ data: [data], liked_ids: [], total: 1, next_cursor: null })));
  assert.equal(shown().picture.record.media_type, 'gif');
  assert.equal(shown().confirmed, true);
  assert.equal(shown().picture.liked, true);
  assert.equal(shown().picture.likes, 12);
  assert.equal(shown().list.pictures[0], shown().picture);
});

test('详情已打开时，更新的列表发现换图，重新确认前只可展示封面', async (t) => {
  const page = await openPage(t);
  const { allPictures, usePictures, usePicture } = await page.load('data/pictures.ts');
  const next = Promise.withResolvers();
  const data = { ...detail.data, id: 1 };
  let details = 0;
  t.mock.method(globalThis, 'fetch', async url => {
    if (url.endsWith('/memes/1')) {
      return ++details === 1 ? Response.json({ data: { ...data, ...gif }, liked_ids: [] }) : next.promise;
    }
    const more = url.includes('cursor=');
    return Response.json({ data: [more ? data : { ...data, id: 2 }], liked_ids: [],
      total: 2, next_cursor: more ? null : 'more' });
  });
  const shown = await page.show(() => ({ ...usePicture(1), list: usePictures(allPictures({}, 1)) }));
  assert.equal(shown().confirmed, true);
  await act(() => shown().list.loadMore());
  assert.equal(shown().confirmed, false);
  assert.equal(details, 2);
  await act(() => next.resolve(Response.json({ data, liked_ids: [] })));
  assert.equal(shown().confirmed, true);
  assert.deepEqual(shown().picture.record, data);
});

test('换图后仍在显示的筛选列表自动刷新，迟到的下一页不能写回旧游标', async (t) => {
  const page = await openPage(t);
  const { allPictures, usePictures, usePicture } = await page.load('data/pictures.ts');
  const next = Promise.withResolvers();
  const data = { ...detail.data, id: 1 };
  let replaced = false;
  const rows = (id, cursor) => Response.json({ data: [{ ...data, id }], liked_ids: [], total: 2, next_cursor: cursor });
  const cursors = [];
  t.mock.method(globalThis, 'fetch', async url => {
    if (url.endsWith('/memes/1')) return Response.json({ data: { ...data, ...(replaced && gif) }, liked_ids: [] });
    const cursor = new URL(url, 'http://127.0.0.1').searchParams.get('cursor');
    cursors.push(cursor);
    if (cursor === 'before') return next.promise;
    if (cursor === 'after') return rows(3, null);
    return replaced ? rows(2, 'after') : rows(1, 'before');
  });
  const shown = await page.show(() => ({
    list: usePictures(allPictures({ media_type: 'static' }, 1)), current: usePicture(1),
  }));
  await act(() => shown().list.loadMore());
  replaced = true;
  await act(() => shown().current.retry());
  assert.deepEqual(shown().list.pictures.map(item => item.id), [2]);
  await act(() => next.resolve(rows(2, null)));
  await act(() => shown().list.loadMore());
  assert.deepEqual(shown().list.pictures.map(item => item.id), [2, 3]);
  assert.deepEqual(cursors, [null, 'before', null, 'after']);
});

for (const from of ['gif', 'static']) {
  const to = from === 'gif' ? 'static' : 'gif';
  test(`${from} 换成 ${to} 后重新取得两种格式的总数和游标，保留 81 张浏览深度`, async t => {
    const page = await openPage(t);
    const { allPictures, usePictures, usePicture } = await page.load('data/pictures.ts');
    const hold = Promise.withResolvers();
    const requests = [];
    let replaced = false;
    const rows = Array.from({ length: 100 }, (_, i) => ({ ...detail.data, id: i + 1, ...(from === 'gif' && gif) }));
    t.mock.method(globalThis, 'fetch', async url => {
      if (url.endsWith('/memes/20')) return Response.json({ data: rows[19], liked_ids: [] });
      const query = new URL(url, 'http://127.0.0.1').searchParams;
      const type = query.get('media_type');
      const start = Number(query.get('cursor'));
      const limit = Number(query.get('limit'));
      requests.push([type, start, limit]);
      if (replaced && type === from && !start) await hold.promise;
      const found = rows.filter(row => (row.media_type ?? 'static') === type);
      return Response.json({ data: found.slice(start, start + limit), liked_ids: [], total: found.length,
        next_cursor: start + limit < found.length ? String(start + limit) : null });
    });
    const list = media_type => page.show(() => usePictures(allPictures({ media_type }, 1)));
    const before = await list(from);
    await act(() => before().loadMore());
    await act(() => before().loadMore());
    assert.equal(before().pictures.length, 81);
    assert.equal((await list(to))().total, 0);
    requests.length = 0;
    replaced = true;
    rows[19] = { ...detail.data, id: 20, ...(to === 'gif' && gif) };
    await page.show(() => usePicture(20));
    const returned = await list(from);
    assert.equal(returned().status, 'loading');
    assert.equal(returned().total, 0);
    assert.equal(returned().hasMore, false);
    assert.equal(returned().pictures.some(item => item.id === 20), false);
    await act(() => hold.resolve());
    assert.equal(returned().total, 99);
    assert.equal(returned().pictures.length, 81);
    assert.equal(returned().pictures.at(-1).id, 82);
    await act(() => returned().loadMore());
    assert.equal(returned().pictures.length, 99);
    assert.equal(returned().hasMore, false);
    const destination = await list(to);
    assert.equal(destination().total, 1);
    assert.deepEqual(destination().pictures.map(item => item.id), [20]);
    assert.deepEqual(requests, [[from, 0, 50], [from, 50, 31], [from, 81, 40], [to, 0, 1]]);
  });
}

test('原图只在允许播放时挂载，偏好改变、失败和停止都会释放原图', async (t) => {
  const page = await openPage(t);
  const { GifPlayer } = await page.load('components/GifPlayer.tsx');
  const motion = Object.assign(new EventTarget(), { matches: true });
  window.matchMedia = () => motion;
  const tree = await page.show(() => GifPlayer({ original: '/original', alt: '测试', autoPlay: true,
    children: (image, loaded) => ({ image, loaded }),
  }).props.children);
  const button = () => tree()[1].props;
  const frame = () => tree()[0];
  assert.equal(frame().image, false);
  await act(button().onClick);
  await act(frame().image.props.onError);
  assert.match(button().children, /重试/);
  await act(button().onClick);
  await act(frame().image.props.onLoad);
  assert.equal(frame().loaded, true);
  await act(button().onClick);
  assert.equal(frame().image, false);
  await act(button().onClick);
  await act(() => { motion.dispatchEvent(new Event('change')); });
  assert.equal(frame().image, false);
});

test('旧版 Safari 使用媒体查询的 addListener 时也能停止播放并移除监听', async (t) => {
  const page = await openPage(t);
  const { GifPlayer } = await page.load('components/GifPlayer.tsx');
  const listeners = new Set();
  const motion = { matches: false, addListener: fn => listeners.add(fn), removeListener: fn => listeners.delete(fn) };
  window.matchMedia = () => motion;
  const tree = await page.show(() => GifPlayer({ original: '/original', alt: '测试', autoPlay: true,
    children: image => image,
  }).props.children);
  assert.equal(tree()[0].type, 'img');
  motion.matches = true;
  await act(() => listeners.forEach(fn => fn()));
  assert.equal(tree()[0], false);
  await page.show(() => null);
  assert.equal(listeners.size, 0);
});

test('管理员预检和替换传文件名和原始字节，头像仍限静态，GIF 超限在上传前提示', async (t) => {
  const page = await openPage(t);
  globalThis.document = { createElement: () => ({}) };
  const { archiveFormat, isPicture } = await page.load('admin/data/files.ts');
  const { api } = await page.load('admin/data/api.ts');
  const file = new File(['GIF89a'], '测试&1.gif', { type: 'image/jpeg' });
  assert.equal(await archiveFormat(file), 'gif');
  assert.equal(await isPicture(file), false);
  assert.equal(await isPicture(new File([Uint8Array.of(255, 216, 255)], '1.jpg')), true);
  await assert.rejects(archiveFormat(new File([file, new Uint8Array(10 * 1024 * 1024)], '超限.gif')), /10 MiB/);
  await assert.rejects(archiveFormat(new File(['RIFF'], '假的.gif')), /JPG、PNG 和 GIF/);
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    assert.equal(init.body, file);
    assert.equal(init.headers['Content-Type'], 'image/jpeg');
    calls.push(url);
    return Response.json({});
  });
  await api.inspect(file);
  await api.replaceOriginal({ id: 9, digest: 'before' }, file);
  assert.deepEqual(calls, ['inspect', 'library/9/image'].map((path) => path + '?name=' + encodeURIComponent(file.name)));
});

test('浏览器缺少 URLSearchParams.size 时仍提交换图和审核的核验信息', async (t) => {
  const page = await openPage(t);
  const { api } = await page.load('admin/data/api.ts');
  t.mock.getter(URLSearchParams.prototype, 'size', () => undefined);
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url) => {
    calls.push(url);
    return Response.json({});
  });
  const picture = { id: 7, digest: 'before' };
  const file = new File(['GIF89a'], '测试 & 1.gif', { type: 'image/gif' });
  const restored = 'e'.repeat(64);
  await api.replaceOriginal(picture, new Blob(), restored);
  await api.replaceOriginal(picture, file);
  await api.replaceOriginal(picture, new Blob());
  await api.accept(picture, {}, { restored });
  await api.accept({ ...picture, similar: 5, indexing: true, twin: 'copy' }, {}, 'bulk');
  await api.accept(picture, {}, {});
  assert.deepEqual(calls, [
    `library/7/image?restored=${restored}`,
    'library/7/image?name=%E6%B5%8B%E8%AF%95+%26+1.gif',
    'library/7/image',
    `inbox/before/accept?restored=${restored}`,
    'inbox/before/accept?bulk=true&expected_indexing=true&expected_similar=5&expected_twin=copy',
    'inbox/before/accept',
  ]);
});

test('文件夹送审保留 MIME 冲突，无声明时让后台识别，头像仍沿用原请求格式', async (t) => {
  const page = await openPage(t);
  const { api } = await page.load('admin/data/api.ts');
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url, init) => {
    calls.push([url.split('?')[0], init.headers['Content-Type']]);
    return Response.json({});
  });
  await api.addToInbox(new File(['GIF89a'], 'typed.gif', { type: 'image/png' }), 'a');
  await api.addToInbox(new File(['GIF89a'], 'ok.gif', { type: 'image/gif' }), 'b');
  await api.addToInbox(new File(['GIF89a'], 'unknown.img'), 'c');
  await api.inspect(new File(['GIF89a'], 'unknown.img'));
  await api.addAvatar('测试', new File(['PNG'], 'face.png', { type: 'image/png' }));
  assert.deepEqual(calls, [
    ['inbox', 'image/png'], ['inbox', 'image/gif'], ['inbox', 'application/octet-stream'],
    ['inspect', 'application/octet-stream'], ['avatars', 'application/octet-stream'],
  ]);
});

test('单帧和多帧 GIF 都只允许人工审核，名称去掉扩展名，筛选不漏掉旧静态图', async (t) => {
  const page = await openPage(t);
  const { queueFor } = await page.load('admin/features/models/queue.ts');
  const { waitingThumbnailOf } = await page.load('admin/data/api.ts');
  const { isIn, reviewName } = await page.load('admin/features/review/opinion.ts');
  const { filterEntries, defaults } = await page.load('admin/features/review/filters.ts');
  const photo = { name: '1.jpg', state: 'waiting', digest: 'a', width: 200, height: 200 };
  const entries = [photo, { ...photo, ...gif, digest: 'b' }, { ...photo, ...gif, digest: 'c', animated: false }];
  assert.deepEqual([...entries, { ...photo, media_type: 'static' }].map(waitingThumbnailOf), [
    'inbox/a/image', 'inbox/b/image?thumbnail=true', 'inbox/c/image?thumbnail=true', 'inbox/a/image?thumbnail=true',
  ]);
  const rows = queueFor(entries, { operator: true, connected: true, jobs: {}, results: {} });
  assert.deepEqual(rows.map((row) => row.selectable), [true, false, false]);
  assert.equal(reviewName('1041  试一下.GIF'), '试一下');
  assert.equal(isIn('clear', { ...entries[1], model: { answer: 'yes' } }), false);
  const filtered = (format) => filterEntries(entries, { ...defaults, format }).map(({ digest }) => digest);
  assert.deepEqual(filtered('gif'), ['b', 'c']);
  assert.deepEqual(filtered('static'), ['a']);
});
