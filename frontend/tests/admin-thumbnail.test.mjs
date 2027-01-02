import assert from 'node:assert/strict';
import test from 'node:test';
import { openPage } from './page.mjs';

async function setup(t, count) {
  const page = await openPage(t);
  let update;
  globalThis.IntersectionObserver = class {
    constructor(callback) { update = callback; }
    observe() {}
    unobserve() {}
  };
  const timers = new Set();
  window.setTimeout = fn => { timers.add(fn); return fn; };
  window.clearTimeout = fn => timers.delete(fn);
  const { observeThumbnail } = await page.load('admin/features/review/thumbnail.ts');
  const images = Array.from({ length: count }, (_, i) => ({
    isConnected: true,
    dataset: { src: 'image-' + i },
    hasAttribute(name) { return name in this; },
    removeAttribute(name) { delete this[name]; },
    decode() { this.job = Promise.withResolvers(); return this.job.promise; },
  }));
  const remove = images.map(observeThumbnail);
  function visibility(items, isIntersecting) {
    update(items.map(target => ({ target, isIntersecting })));
  }
  function tick() {
    for (const timer of timers) timer();
    timers.clear();
  }
  return { images, remove, visibility, tick };
}

test('快速滑过不读原图，同时最多解码四张，失败和卸载时让下一张继续', async t => {
  const { images, remove, visibility, tick } = await setup(t, 8);
  visibility(images, true);
  visibility([images[0]], false);
  tick();
  assert.deepEqual(images.filter(i => i.src), images.slice(1, 5));
  images[1].job.reject();
  await Promise.resolve();
  assert.equal(images[1].dataset.state, 'failed');
  assert.equal(images[5].src, 'image-5');
  remove[2]();
  await Promise.resolve();
  assert.equal(images[6].src, 'image-6');
  assert.equal(images[7].src, undefined);
});

test('滑回时忽略取消的解码任务，最近十二张可直接回看', async t => {
  const { images, visibility, tick } = await setup(t, 13);
  visibility([images[0]], true);
  tick();
  const stale = images[0].job;
  visibility([images[0]], false);
  for (const image of images) {
    visibility([image], true);
    tick();
    image.job.resolve();
    await Promise.resolve();
    visibility([image], false);
  }
  stale.reject();
  await Promise.resolve();
  assert.equal(images[0].src, undefined);
  assert.equal(images[0].dataset.state, undefined);
  const last = images.at(-1);
  const job = last.job;
  visibility([last], true);
  tick();
  assert.equal(last.dataset.state, 'ready');
  assert.equal(last.job, job);
  assert.equal(images.filter(i => i.src).length, 12);
});
