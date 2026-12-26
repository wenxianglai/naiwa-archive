/** 只移动正文分组。导航、工具栏和浮层留在原位，缩略图沿用自己的淡入。 */
export function enterPage(direction: number, selector: string) {
  const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
  if (!direction || motion.matches) return;

  const groups = document.querySelectorAll<HTMLElement>(selector);
  if (!groups.length) return;
  const animations = [...groups].map((group) => group.animate(
    [{ translate: `${direction * 8}px 0` }, { translate: '0 0' }],
    { duration: 260, easing: 'cubic-bezier(.2, .8, .25, 1)' },
  ));

  const listeners = new AbortController();
  const stop = () => {
    listeners.abort();
    for (const animation of animations) animation.cancel();
  };
  for (const type of ['keydown', 'pointerdown', 'touchstart', 'wheel', 'resize']) {
    window.addEventListener(type, stop, { passive: true, signal: listeners.signal });
  }
  motion.addEventListener('change', stop, { signal: listeners.signal });
  animations[0].onfinish = stop;
  return stop;
}
