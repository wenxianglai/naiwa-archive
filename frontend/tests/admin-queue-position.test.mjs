import assert from 'node:assert/strict';
import test from 'node:test';
import { rememberQueuePosition } from '../src/admin/features/review/queuePosition.ts';

function makeQueue() {
  const queue = { scrollTop: 0, offsetTop: 20, clientHeight: 500 };
  queue.children = Array.from({ length: 1281 }, () => ({ parentElement: queue }));
  queue.layout = (columns, size) => {
    queue.children.forEach((tile, i) => {
      tile.offsetTop = queue.offsetTop + 6 + Math.floor(i / columns) * (size + 12);
      tile.offsetHeight = size;
    });
    queue.scrollHeight = Math.ceil(queue.children.length / columns) * (size + 12);
  };
  queue.layout(4, 160);
  return queue;
}

test('拖动分隔条来回跨越列数时，保持首图和裁剪比例', () => {
  const queue = makeQueue();
  const start = queue.scrollTop = 6 + 104 * 172 + 40;
  const restore = rememberQueuePosition(queue);
  for (const [columns, size] of [[3, 152], [2, 128], [4, 160]]) {
    queue.layout(columns, size);
    restore();
    assert.equal(queue.scrollTop, queue.children[416].offsetTop - queue.offsetTop + size / 4);
  }
  assert.equal(queue.scrollTop, start);
});

test('首尾停靠，队列换组后不跟随已移除的图片滚动', () => {
  const queue = makeQueue();
  const top = rememberQueuePosition(queue);
  queue.scrollTop = queue.scrollHeight - queue.clientHeight;
  const bottom = rememberQueuePosition(queue);
  queue.layout(2, 120);
  bottom();
  assert.equal(queue.scrollTop, queue.scrollHeight);
  top();
  assert.equal(queue.scrollTop, 0);
  queue.scrollTop = 500;
  const restore = rememberQueuePosition(queue);
  queue.children.forEach(tile => { tile.parentElement = null; });
  queue.scrollTop = 0;
  restore();
  assert.equal(queue.scrollTop, 0);
});
