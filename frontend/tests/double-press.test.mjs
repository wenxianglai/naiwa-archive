import assert from 'node:assert/strict'
import { test } from 'node:test'
import { ignoreSecondPress } from '../src/doublePress.ts'

test('注销确认按钮出现在原位置时拦截连点，填写密码后可以立即确认', (t) => {
  const events = {}
  class Button {
    closest() { return this }
  }
  class Input extends Button {
    autocomplete = 'current-password'
  }
  const confirm = new Button()
  globalThis.Element = Button
  globalThis.HTMLInputElement = Input
  globalThis.document = {
    addEventListener(type, listener) { events[type] = listener },
    elementFromPoint() { return confirm },
  }
  t.after(() => {
    delete globalThis.document
    delete globalThis.Element
    delete globalThis.HTMLInputElement
  })
  ignoreSecondPress()
  function blocked(target, timeStamp) {
    let prevented = false
    events.click({
      target, timeStamp, detail: 1, clientX: 195, clientY: 714,
      preventDefault() { prevented = true },
      stopPropagation() {},
    })
    return prevented
  }
  assert.equal(blocked(new Button(), 100), false)
  assert.equal(blocked(confirm, 110), true)
  events.input({ target: new Input(), isTrusted: false })
  assert.equal(blocked(confirm, 120), true)
  events.input({ target: new Input(), isTrusted: true })
  assert.equal(blocked(confirm, 130), false)
})
