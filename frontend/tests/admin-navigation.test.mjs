import assert from 'node:assert/strict';
import test from 'node:test';
import { openPage } from './page.mjs';

async function navigation(t) {
  const page = await openPage(t);
  window.location = new URL('http://127.0.0.1/admin/');
  globalThis.document = { createElement: () => ({}) };
  globalThis.matchMedia = () => ({ matches: false });
  const header = await page.load('admin/components/Header.tsx');
  return { page, ...header };
}

test('后台导航区分图片审核、投稿和图片详情', async (t) => {
  const { linkIndex } = await navigation(t);
  assert.notEqual(linkIndex('/review/submissions'), linkIndex('/review'));
  assert.notEqual(linkIndex('/review/submissions'), -1);
  assert.equal(linkIndex('/review/abc'), linkIndex('/review'));
  assert.equal(linkIndex('/pictures/NW-000042'), linkIndex('/pictures'));
  assert.equal(linkIndex('/users/avatars'), linkIndex('/users'));
  assert.equal(linkIndex('/unknown'), -1);
});

test('审核快捷键只触发一次可用操作，输入、选字、弹窗或长按时不执行', async (t) => {
  const { page, useShortcuts } = await navigation(t);
  let editing = false;
  let dialog = false;
  let clicks = 0;
  globalThis.HTMLElement = class extends EventTarget {
    closest() { return editing; }
    matches() { return false; }
  };
  const button = { offsetWidth: 100, closest: () => false, click: () => { clicks++; } };
  globalThis.document = Object.assign(new HTMLElement(), {
    documentElement: { toggleAttribute() {} },
    querySelector: (selector) => selector === 'dialog[open]' ? dialog : button,
  });
  await page.show(() => useShortcuts(() => {}));
  const press = (options) => document.dispatchEvent(Object.assign(new Event('keydown'), { key: 'a', ...options }));
  press();
  assert.equal(clicks, 1);
  press({ repeat: true });
  press({ isComposing: true });
  press({ ctrlKey: true });
  editing = true;
  press();
  editing = false;
  dialog = true;
  press();
  dialog = false;
  button.disabled = true;
  press();
  assert.equal(clicks, 1);
});
