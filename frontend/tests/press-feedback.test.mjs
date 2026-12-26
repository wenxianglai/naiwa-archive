import assert from 'node:assert/strict'
import { test } from 'node:test'
import { showPressFeedback } from '../src/pressFeedback.ts'

class Control {
  selector = 'button'
  pressed = false
  unavailable = false
  matches(list) {
    return list.includes(':disabled') ? this.unavailable : list.split(', ').includes(this.selector)
  }
  closest(list) { return this.matches(list) ? this : null }
  setAttribute(name) { if (name === 'data-press') this.pressed = true }
  removeAttribute(name) { if (name === 'data-press') this.pressed = false }
}

function setup(t) {
  const watched = new Set()
  let changed
  const globals = {
    window: new EventTarget(),
    document: new EventTarget(),
    Element: Control,
    HTMLLabelElement: class extends Control { selector = 'label.hit' },
    MutationObserver: class {
      constructor(callback) { changed = callback }
      observe(control) { watched.add(control) }
      disconnect() { watched.clear() }
    },
  }
  Object.assign(globalThis, globals)
  t.after(() => { for (const key of Object.keys(globals)) delete globalThis[key] })
  showPressFeedback()

  const target = new Control()
  function send(type, props) {
    const event = Object.assign(new Event(type, { cancelable: true }), props)
    Object.defineProperty(event, 'target', { value: target })
    assert.ok(document.dispatchEvent(event))
  }
  return { target, send, watched, changed }
}

test('按钮响应空格和回车，链接只响应回车，输入框不响应', t => {
  const { target, send } = setup(t)
  for (const selector of ['button', 'a[href]', 'input']) {
    target.selector = selector
    for (const key of [' ', 'Enter']) {
      send('keydown', { key })
      send('keyup', { key: 'Shift' })
      assert.equal(target.pressed, selector === 'button' || (selector === 'a[href]' && key === 'Enter'))
      send('keyup', { key })
      assert.equal(target.pressed, false)
    }
  }
})

test('按住空格时复选框和标签共用反馈，回车不切换复选框', t => {
  const { target, send } = setup(t)
  const label = new HTMLLabelElement()
  target.selector = 'input[type="checkbox"]'
  target.closest = () => label
  label.control = target
  send('keydown', { key: 'Enter' })
  assert.equal(label.pressed, false)
  send('keydown', { key: ' ' })
  assert.equal(label.pressed, true)
  send('keyup', { key: ' ' })
  assert.equal(label.pressed, false)
})

test('切换焦点、离开窗口或提交都结束按压，按住不放不会再次触发反馈', t => {
  const { target, send, watched, changed } = setup(t)
  for (const cancel of [
    () => send('focusout'),
    () => send('visibilitychange'),
    () => window.dispatchEvent(new Event('blur')),
    () => {
      target.unavailable = true
      changed([{ target }])
      target.unavailable = false
    },
  ]) {
    send('keydown', { key: 'Enter' })
    assert.ok(watched.has(target))
    cancel()
    send('keydown', { key: 'Enter', repeat: true })
    assert.equal(target.pressed, false)
    assert.equal(watched.size, 0)
  }
  target.unavailable = true
  send('keydown', { key: ' ' })
  assert.equal(target.pressed, false)
})

test('触笔按住复选框标签时，拖动、取消、松手或第二根手指都会结束反馈', t => {
  const { target, send, watched } = setup(t)
  const label = new HTMLLabelElement()
  label.control = new Control()
  target.closest = () => label
  const pen = { pointerType: 'pen', pointerId: 1, isPrimary: true, button: 0, clientX: 1, clientY: 1 }
  for (const type of ['pointermove', 'pointercancel', 'pointerup', 'lostpointercapture', 'pointerdown']) {
    send('pointerdown', pen)
    send('pointerup', { pointerId: 2 })
    send('pointermove', { ...pen, clientY: 7 })
    assert.ok(label.pressed && watched.has(label.control))
    send(type, { ...pen, isPrimary: false, clientY: 8 })
    assert.equal(label.pressed, false)
  }
  label.control.unavailable = true
  send('pointerdown', pen)
  assert.equal(label.pressed, false)
})
