import type { RefObject } from 'react';
import { useCallback, useEffect, useEffectEvent, useRef } from 'react';

export function rotation(layer: Element) {
  const { m31, m33 } = new DOMMatrix(getComputedStyle(layer).transform);
  return Math.atan2(m31, m33) * 180 / Math.PI;
}

type Drag = {
  pointerId: number;
  startX: number;
  startY: number;
  x: number;
  time: number;
  speed: number;
  preview: HTMLElement | null;
  degreesPerPixel: number;
};

// 圆环：手指左右滑就转动，键盘可以一张一张地选。鼠标直接点图片，不用转。
// 返回一个函数，用它选上一张（-1）或下一张（1）
export function useRing(ringRef: RefObject<HTMLDivElement | null>, movePreview: (way: number) => void) {
  const moveRef = useRef<(way: number) => void>(() => {});
  const swipePreview = useEffectEvent(movePreview);

  useEffect(() => {
    const ring = ringRef.current;
    const box = ring?.parentElement;
    if (!ring || !box) return;
    const dial = ring.querySelector<HTMLElement>('.dial');
    const deal = ring.querySelector<HTMLElement>('.deal');
    const spin = ring.querySelector<HTMLElement>('.spin');
    if (!dial || !deal || !spin) return;
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');

    // .dial 上写着手指和键盘转过的角度。.spin 自己一直在转，手指按着时暂停
    let angle = 0;
    // 手指按着时的记录
    let drag: Drag | null = null;
    let wasDragged = false; // 刚才是在转圆环，不是在点图片
    let frame = 0;
    let snapBack: Animation | undefined;

    function turnBy(degrees: number) {
      angle += degrees;
      dial!.style.transform = `rotateY(${angle.toFixed(2)}deg)`;
    }

    function stop() {
      cancelAnimationFrame(frame);
      snapBack?.cancel();
      snapBack = undefined;
      spin!.style.animationPlayState = '';
      if (drag?.preview) {
        drag.preview.style.translate = '';
        delete drag.preview.dataset.swiping;
      }
      drag = null;
    }

    function cancel(event?: PointerEvent) {
      if (event && event.pointerId !== drag?.pointerId) return;
      if (drag) wasDragged = true;
      stop();
    }

    function onPointerDown(event: PointerEvent) {
      // 第二根手指可能落在圆环外面，立即交给浏览器缩放。
      if (drag) return cancel();
      if (!event.isPrimary || !(event.target instanceof Element) || !box!.contains(event.target)) return;
      wasDragged = false;
      if (event.pointerType === 'mouse' || event.button !== 0) return;
      if ((window.visualViewport?.scale ?? 1) > 1.01) return;
      if (event.clientX < 24 || event.clientX > window.innerWidth - 24) return;
      const preview = event.target.closest('.spotlight')?.querySelector<HTMLElement>('.picked-card') ?? null;
      if (!preview && !ring!.contains(event.target)) return;

      stop();
      const focused = document.activeElement;
      if (focused instanceof HTMLElement && ring!.contains(focused)) {
        // 键盘转到一半时，接着画面上的角度拖动。
        const visible = rotation(dial!);
        focused.blur();
        turnBy(visible - angle);
      }
      if (!preview) spin!.style.animationPlayState = 'paused';
      // 用实际半径把位移换成圆弧，屏幕大小改变时，正前方的图片也能跟住手指。
      const radius = -new DOMMatrix(getComputedStyle(ring!.querySelector('.tilt')!).transform).m43;
      drag = {
        pointerId: event.pointerId,
        startX: event.clientX,
        startY: event.clientY,
        x: event.clientX,
        time: event.timeStamp,
        speed: 0,
        preview,
        degreesPerPixel: 180 / Math.PI / Math.max(1, radius),
      };
    }

    function onPointerMove(event: PointerEvent) {
      if (drag?.pointerId !== event.pointerId) return;
      const dx = event.clientX - drag.startX;
      const dy = event.clientY - drag.startY;
      if (!wasDragged) {
        if (Math.hypot(dx, dy) <= 6) return;
        if (Math.abs(dx) < Math.abs(dy) * 1.25) return cancel();
        wasDragged = true;
      }
      if (drag.preview) {
        drag.preview.dataset.swiping = '';
        drag.preview.style.translate = `${Math.max(-48, Math.min(48, dx))}px`;
        return;
      }
      const degrees = (event.clientX - drag.x) * drag.degreesPerPixel;
      const elapsed = Math.max(1, event.timeStamp - drag.time);
      turnBy(degrees);
      // 按毫秒平滑速度，掉头时丢掉前一个方向的惯性。
      if (degrees * drag.speed < 0) drag.speed = 0;
      drag.speed += (degrees / elapsed - drag.speed) * (1 - Math.exp(-elapsed / 32));
      drag.x = event.clientX;
      drag.time = event.timeStamp;
    }

    function release(event: PointerEvent) {
      if (drag?.pointerId !== event.pointerId) return;
      if (event.clientX !== drag.x) onPointerMove(event);
      if (!drag || !wasDragged) return stop();
      if (drag.preview) {
        const dx = event.clientX - drag.startX;
        const dy = event.clientY - drag.startY;
        const { preview } = drag;
        const from = preview.style.translate;
        stop();
        if (Math.abs(dx) >= 32 && Math.abs(dx) > Math.abs(dy) * 1.25) swipePreview(dx < 0 ? 1 : -1);
        else if (!motion.matches) {
          snapBack = preview.animate([{ translate: from }, { translate: '0px' }], {
            duration: 160, easing: 'ease-out',
          });
        }
        return;
      }

      // 松手后最多滑过两张，停住 90 毫秒再松手就不滑。按实际时间减速，避免高刷屏上提前停下。
      const speed = drag.speed * Math.max(0, 1 - (event.timeStamp - drag.time) / 90);
      const duration = 320;
      const distance = Math.max(-72, Math.min(72, speed * duration / 3));
      if (motion.matches || Math.abs(distance) < .5) return stop();
      drag = null;
      const start = performance.now();
      const from = angle;
      function roll(now: number) {
        const t = Math.min(1, Math.max(0, now - start) / duration);
        turnBy(from + distance * (1 - (1 - t) ** 3) - angle);
        if (t < 1) frame = requestAnimationFrame(roll);
        else stop();
      }
      frame = requestAnimationFrame(roll);
    }

    function onMotionChange() {
      if (motion.matches && !drag) stop();
    }

    // 转完圆环松开手指时，不要点开手指下面的图片
    function suppressClickAfterDrag(event: MouseEvent) {
      if (wasDragged && event.detail > 0) event.stopPropagation();
    }

    function turned() {
      return angle + rotation(deal!) + rotation(spin!);
    }

    // 用键盘选到了一张图片。圆环停下来（见 index.css），从近的一边把这一张转到最前面
    function onFocusIn(event: FocusEvent) {
      stop();
      wasDragged = false; // 不然按回车会被当成滑动以后的那一次点击

      const index = [...ring!.querySelectorAll('button')].indexOf(event.target as HTMLButtonElement);
      const degrees = -turned() - index * 36; // 相邻两张隔 36 度
      turnBy(degrees - Math.round(degrees / 360) * 360);
    }

    moveRef.current = (way) => {
      const buttons = [...ring.querySelectorAll('button')];
      const chosen = buttons.indexOf(document.activeElement as HTMLButtonElement);
      const next = chosen < 0 ? Math.round(-turned() / 36) : chosen + way; // 还没有选过时，先选最前面的一张
      buttons[(next % buttons.length + buttons.length) % buttons.length]?.focus({ preventScroll: true });
    };

    ring.addEventListener('focusin', onFocusIn);
    // 不把触点捕获到父元素，轻点时 click 才会落到原图上。
    window.addEventListener('pointerdown', onPointerDown);
    window.addEventListener('pointermove', onPointerMove);
    window.addEventListener('pointerup', release);
    window.addEventListener('pointercancel', cancel);
    box.addEventListener('lostpointercapture', cancel);
    box.addEventListener('click', suppressClickAfterDrag, true);
    motion.addEventListener('change', onMotionChange);

    return () => {
      stop();
      ring.removeEventListener('focusin', onFocusIn);
      window.removeEventListener('pointerdown', onPointerDown);
      window.removeEventListener('pointermove', onPointerMove);
      window.removeEventListener('pointerup', release);
      window.removeEventListener('pointercancel', cancel);
      box.removeEventListener('lostpointercapture', cancel);
      box.removeEventListener('click', suppressClickAfterDrag, true);
      motion.removeEventListener('change', onMotionChange);
    };
  }, [ringRef]);

  return useCallback((way: number) => moveRef.current(way), []);
}
