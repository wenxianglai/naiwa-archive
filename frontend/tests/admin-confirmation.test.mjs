import assert from 'node:assert/strict';
import test from 'node:test';
import { act } from 'react';
import { openPage } from './page.mjs';

const question = { icon: 'pictures', title: '放弃修改', message: '放弃尚未保存的修改？', action: '放弃修改' };

async function setup(t) {
  const page = await openPage(t);
  window.location = new URL('http://127.0.0.1/admin/');
  globalThis.document = { createElement: () => ({}) };
  const { useConfirmation } = await page.load('admin/components/useConfirmation.tsx');
  return page.show(useConfirmation);
}

test('重复打开不会覆盖待确认操作，关闭默认为取消', async t => {
  const current = await setup(t);
  let answer;
  act(() => { answer = current().ask(question); });
  assert.equal(await current().ask(question), false);
  act(() => current().confirmation.props.onClosed());
  assert.equal(await answer, false);
  assert.equal(current().confirmation, undefined);
});

test('确认仅对当前弹窗生效', async t => {
  const current = await setup(t);
  for (const returnValue of ['accept', '']) {
    let answer;
    act(() => { answer = current().ask(question); });
    const props = current().confirmation.props;
    props.ref.current = { returnValue };
    act(() => props.onClosed());
    assert.equal(await answer, returnValue === 'accept');
  }
});
