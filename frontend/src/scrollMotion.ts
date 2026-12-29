// 页面只有一个滚动位置。新的定位接着当前位置走，旧的到达回调也一起取消。
let stopScroll: (() => void) | undefined;

function scrollPage(top: number, onArrival?: () => void): () => void {
  stopScroll?.();
  const from = window.scrollY;
  const distance = Math.abs(from - top);
  const duration = Math.min(480, 280 + 50 * Math.sqrt(distance / window.innerHeight));
  const start = performance.now();
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  const listeners = new AbortController();
  const { signal } = listeners;
  let frame = 0;

  function cancel() {
    if (signal.aborted) return;
    cancelAnimationFrame(frame);
    listeners.abort();
    stopScroll = undefined;
  }
  function finish() {
    cancel();
    window.scrollTo({ top, behavior: 'instant' });
    if (Math.abs(window.scrollY - top) < 1) onArrival?.();
  }
  function step(now: number) {
    const elapsed = Math.max(0, now - start);
    if (elapsed >= duration) return finish();
    const remaining = (1 - elapsed / duration) ** 3;
    window.scrollTo({ top: top + (from - top) * remaining, behavior: 'instant' });
    frame = requestAnimationFrame(step);
  }

  if (motion.matches || distance < 1) {
    finish();
    return cancel;
  }
  stopScroll = cancel;
  for (const type of ['wheel', 'pointerdown', 'touchstart']) {
    window.addEventListener(type, cancel, { capture: true, passive: true, signal });
  }
  window.addEventListener('keydown', cancel, { capture: true, signal });
  motion.addEventListener('change', finish, { signal });
  frame = requestAnimationFrame(step);
  return cancel;
}

export function scrollToTop(onArrival?: () => void): () => void {
  return scrollPage(0, onArrival);
}

/** 只滚动页面，按元素的 scroll-margin 给顶栏和底栏留位置。 */
export function revealInPage(element: HTMLElement, block: 'nearest' | 'start' = 'nearest'): () => void {
  const rect = element.getBoundingClientRect();
  const style = getComputedStyle(element);
  const above = rect.top - parseFloat(style.scrollMarginTop);
  const below = rect.bottom + parseFloat(style.scrollMarginBottom) - window.innerHeight;
  // 两边同时露出或同时超出屏幕时保持原位。
  let delta = 0;
  if (block === 'start') delta = above;
  else if (above < 0 && below < 0) delta = Math.max(above, below);
  else if (above > 0 && below > 0) delta = Math.min(above, below);
  const end = document.documentElement.scrollHeight - window.innerHeight;
  return scrollPage(Math.max(0, Math.min(window.scrollY + delta, end)));
}
