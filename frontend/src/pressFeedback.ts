const ringCard = '.ring:not([data-look="blurred"]) .card';
const controls = [
  'button',
  'a[href]',
  '[role="option"]',
  ringCard,
  'label.hit',
  '.cells i',
  '.calendar i[data-shade]:not([data-shade="0"])',
].join(', ');
const unavailable = ':disabled, [aria-disabled="true"], [aria-busy="true"]';

type Press =
  | { control: Element; key: string }
  | { control: Element; pointerId: number; x: number; y: number };

// 鼠标用原生 :active。触屏和键盘只补上按下的外观，点击仍由浏览器触发。
export function showPressFeedback(): void {
  let press: Press | null = null;
  const passive = { passive: true, capture: true };

  // 回车按下就可能开始提交。只在按住期间留意当前控件，避免它恢复可用时又显示按下。
  const watch = new MutationObserver((changes) => {
    if (changes.some(({ target }) => target instanceof Element && target.matches(unavailable))) clear();
  });
  const attributes = { attributeFilter: ['disabled', 'aria-disabled', 'aria-busy'] };

  function start(next: Press, target = next.control) {
    const { control } = next;
    const input = control instanceof HTMLLabelElement ? control.control : target;
    if (!input || input.matches(unavailable) || control.matches(unavailable)) return;
    press = next;
    control.setAttribute('data-press', '');
    watch.observe(control, attributes);
    if (input !== control) watch.observe(input, attributes);
    if ('pointerId' in next) document.addEventListener('pointermove', move, passive);
  }

  function clear() {
    if (!press) return;
    watch.disconnect();
    press.control.removeAttribute('data-press');
    press = null;
    document.removeEventListener('pointermove', move, true);
  }

  function move(event: PointerEvent) {
    if (!press || !('pointerId' in press) || press.pointerId !== event.pointerId) return;
    if (Math.hypot(event.clientX - press.x, event.clientY - press.y) > 6) clear();
  }

  function release(event: PointerEvent) {
    if (press && 'pointerId' in press && press.pointerId === event.pointerId) clear();
  }

  function pointerDown(event: PointerEvent) {
    if (press && 'key' in press) clear();
    if (event.pointerType !== 'touch' && event.pointerType !== 'pen') return;
    if (press || !event.isPrimary) return clear();
    if (event.button !== 0 || !(event.target instanceof Element)) return;
    const control = event.target.closest(controls);
    if (control) start({ control, pointerId: event.pointerId, x: event.clientX, y: event.clientY });
  }

  function keyDown(event: KeyboardEvent) {
    const { key, target } = event;
    if (press || event.repeat || event.isComposing || event.defaultPrevented) return;
    if (key !== 'Enter' && key !== ' ') return;
    if (!(target instanceof Element)) return;
    if (key === ' ' && target.matches('input[type="checkbox"]')) {
      const label = target.closest('label.hit');
      if (label) start({ control: label, key }, target);
      return;
    }
    if (!target.matches(key === 'Enter' ? 'button, a[href]' : 'button')) return;
    // 圆环的键盘按钮是透明的，按压效果画在外层卡片上。
    start({ control: target.closest(ringCard) ?? target, key }, target);
  }

  document.addEventListener('pointerdown', pointerDown, passive);
  document.addEventListener('pointerup', release, passive);
  document.addEventListener('pointercancel', release, passive);
  document.addEventListener('lostpointercapture', release, passive);
  document.addEventListener('dragstart', clear, true);
  document.addEventListener('keydown', keyDown);
  document.addEventListener('keyup', (event) => {
    if (press && 'key' in press && press.key === event.key) clear();
  }, true);
  document.addEventListener('focusout', () => {
    if (press && 'key' in press) clear();
  }, true);
  document.addEventListener('visibilitychange', clear);
  window.addEventListener('blur', clear);
}
