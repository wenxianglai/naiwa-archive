import assert from 'node:assert/strict';
import test from 'node:test';
import { openPage } from './page.mjs';

const entry = {
  name: '0001 奶蛙娘伸手打招呼.jpg',
  digest: 'first',
  state: 'waiting',
  model: { answer: 'yes', tag: ['挥手'], series: '奶蛙娘' },
};

async function review(t) {
  const page = await openPage(t);
  const saved = new Map();
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: (key) => saved.get(key) ?? null,
      setItem: (key, value) => saved.set(key, value),
      removeItem: (key) => saved.delete(key),
    },
  });
  window.clearTimeout = clearTimeout;
  globalThis.document = { createElement: () => ({}), querySelectorAll: () => [] };
  const { api } = await page.load('admin/data/api.ts');
  api.inspect = async ({ name }) => ({ digest: name });
  return page;
}

test('待审图去掉文件名前的导出序号，保留模型的合集和标签', async (t) => {
  const page = await review(t);
  const { labelsFor } = await page.load('admin/features/review/opinion.ts');
  assert.deepEqual(labelsFor(entry), { name: '奶蛙娘伸手打招呼', tag: ['挥手'], series: '奶蛙娘' });
  const nameOf = (name) => labelsFor({ ...entry, name }).name;
  assert.equal(nameOf('3.14 快乐.png'), '3.14 快乐');
  assert.equal(nameOf('0001号.jpg'), '0001号');
  assert.equal(nameOf('0001.jpg'), null);
  assert.equal(nameOf('NW-000001.png'), null);
  assert.equal(nameOf('abcdef12'.repeat(8) + '.png'), null);
  assert.equal(nameOf('0002 ' + '𠮷'.repeat(41) + '.jpg'), '𠮷'.repeat(40));
});

test('来源名称优先于文件名，手动清空后重新读取仍为空', async (t) => {
  const page = await review(t);
  const { labelsFor, suggestionFor } = await page.load('admin/features/review/opinion.ts');
  const { keepDraft } = await page.load('admin/data/drafts.ts');
  const picture = { ...entry, model: null, source_title: '早上好' };
  assert.equal(labelsFor(picture).name, '早上好');
  keepDraft(entry.digest, { name: null, tag: [], series: null }, suggestionFor(picture));
  assert.equal(labelsFor(picture).name, null);
});

test('批量通过时，清单可以只写标签、指定名称或明确留空', async (t) => {
  const page = await review(t);
  const { prepareBatch, addToInbox } = await page.load('admin/features/review/intake.ts');
  const { acceptRound } = await page.load('admin/features/review/together.ts');
  const { api } = await page.load('admin/data/api.ts');
  const { keepDraft } = await page.load('admin/data/drafts.ts');
  const manifest = {
    '挥手.jpg': { tag: ['招呼'] },
    '微笑.jpg': { name: '笑一笑' },
    '再见.jpg': { name: null },
    '睡觉.jpg': { name: '晚安' },
  };
  keepDraft('睡觉.jpg', { name: '做个好梦', tag: [], series: null });
  const files = Object.keys(manifest).map((name) => new File([Uint8Array.of(255, 216, 255)], name));
  files.push(new File([JSON.stringify(manifest)], 'manifest.json'));
  const batch = await prepareBatch({ files, folders: 0 });
  api.addToInbox = async ({ name }) => ({ digest: name, state: 'waiting', added: true });
  await addToInbox(batch);
  assert.deepEqual(batch.refused, []);
  const left = batch.pictures.map(({ digest }) => ({
    ...entry, digest, name: digest, source_title: '你好', restore_issues: [],
  }));
  const accepted = {};
  api.accept = async ({ name }, labels) => {
    accepted[name] = labels;
    return { status: 'imported', id: 1 };
  };
  await acceptRound({ left, accepted: [], refused: [] }, () => true);
  assert.deepEqual(accepted['挥手.jpg'], { name: '你好', tag: ['招呼'], series: null });
  assert.equal(accepted['微笑.jpg'].name, '笑一笑');
  assert.equal(accepted['再见.jpg'].name, null);
  assert.equal(accepted['睡觉.jpg'].name, '做个好梦');
});

test('上传弹窗清空名称后，审核页不再自动填回', async (t) => {
  const page = await review(t);
  const { replaceDraft } = await page.load('admin/data/drafts.ts');
  const { labelsFor } = await page.load('admin/features/review/opinion.ts');
  replaceDraft(entry.digest, { name: '早上好', tag: [], series: null });
  replaceDraft(entry.digest, { name: null, tag: [], series: null });
  assert.equal(labelsFor(entry).name, null);
});

test('撤销清单补名后恢复先前的标签草稿', async (t) => {
  const page = await review(t);
  const { prepareBatch, addToInbox, takeBack } = await page.load('admin/features/review/intake.ts');
  const { api } = await page.load('admin/data/api.ts');
  const { labelsFor } = await page.load('admin/features/review/opinion.ts');
  api.inspect = async () => ({ digest: entry.digest });
  api.addToInbox = async () => ({ digest: entry.digest, state: 'waiting', added: false });
  api.undoAdd = async () => assert.fail('没有新文件时无需删除图片');
  async function add(labels) {
    const files = [
      new File([Uint8Array.of(255, 216, 255)], entry.name),
      new File([JSON.stringify({ [entry.name]: labels })], 'manifest.json'),
    ];
    const batch = await prepareBatch({ files, folders: 0 });
    await addToInbox(batch);
    return batch;
  }
  await add({ tag: ['招手'] });
  const batch = await add({ name: '早上好' });
  assert.equal(labelsFor(entry).name, '早上好');
  assert.deepEqual(await takeBack(batch), { removed: 0, restored: 1, retry: [] });
  assert.deepEqual(labelsFor(entry), { name: '奶蛙娘伸手打招呼', tag: ['招手'], series: null });
});
