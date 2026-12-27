import type { RefObject } from 'react';
import { useCallback, useEffect, useRef } from 'react';

// 圆环：手指左右滑就转动，键盘可以一张一张地选。鼠标直接点图片，不用转。
// 返回一个函数，用它选上一张（-1）或下一张（1）
export function useRing(ringRef: RefObject<HTMLDivElement | null>): (way: number) => void {
  const moveRef = useRef<(way: number) => void>(() => {});

  useEffect(() => {
    const ring = ringRef.current;
    if (!ring) return;
    const dial = ring.querySelector<HTMLElement>('.dial');
    const spin = ring.querySelector<HTMLElement>('.spin');
    if (!dial || !spin) return;

    // .dial 上写着手指和键盘转过的角度。.spin 自己一直在转，手指按着时暂停
    let angle = 0;
    // 手指按着时的记录
    let drag: { pointerId: number; startX: number; x: number; time: number; speed: number } | null = null;
    let wasDragged = false; // 刚才是在转圆环，不是在点图片
    let frame = 0;

    function turnBy(degrees: number) {
      angle += degrees;
      dial!.style.transform = `rotateY(${angle.toFixed(2)}deg)`;
    }

    function onPointerDown(event: PointerEvent) {
      if (!event.isPrimary) return;
      wasDragged = false;
      if (event.pointerType === 'mouse') return;

      // 换成用手指了，键盘选到的不算了
      const focused = document.activeElement;
      if (focused instanceof HTMLElement && ring!.contains(focused)) focused.blur();

      cancelAnimationFrame(frame);
      spin!.style.animationPlayState = 'paused';
      drag = {
        pointerId: event.pointerId,
        startX: event.clientX,
        x: event.clientX,
        time: event.timeStamp,
        speed: 0,
      };
      ring!.setPointerCapture(event.pointerId); // 手指滑到圆环外面也继续转
    }

    function onPointerMove(event: PointerEvent) {
      if (drag?.pointerId !== event.pointerId) return;
      if (Math.abs(event.clientX - drag.startX) > 6) wasDragged = true;

      const degrees = (event.clientX - drag.x) * 0.36;
      const elapsed = Math.max(1, event.timeStamp - drag.time);
      turnBy(degrees);
      // 速度是一帧（16.7 毫秒）转多少度。和前几次平均一下，松手前抖一下也不会乱转
      drag.speed = drag.speed * 0.4 + (degrees / elapsed) * 16.7 * 0.6;
      drag.x = event.clientX;
      drag.time = event.timeStamp;
    }

    function release(event: PointerEvent) {
      if (drag?.pointerId !== event.pointerId) return;
      const hasPaused = event.timeStamp - drag.time > 90; // 停住以后才松手，就不再滚
      const lessMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
      let speed = hasPaused || lessMotion.matches ? 0 : drag.speed;
      drag = null;

      function roll() {
        speed *= 0.95;
        if (Math.abs(speed) < 0.06) {
          spin!.style.animationPlayState = '';
          return;
        }
        turnBy(speed);
        frame = requestAnimationFrame(roll);
      }
      roll();
    }

    // 转完圆环松开手指时，不要点开手指下面的图片
    function suppressClickAfterDrag(event: MouseEvent) {
      if (wasDragged) event.stopPropagation();
    }

    // 圆环现在一共转了多少度，包括 .spin 自己转的
    function turned() {
      const { m11, m31 } = new DOMMatrix(getComputedStyle(spin!).transform);
      return angle + (Math.atan2(m31, m11) * 180) / Math.PI;
    }

    // 用键盘选到了一张图片。圆环停下来（见 index.css），从近的一边把这一张转到最前面
    function onFocusIn(event: FocusEvent) {
      cancelAnimationFrame(frame); // 手指刚松开时，圆环可能还在滚
      spin!.style.animationPlayState = '';
      wasDragged = false; // 不然按回车会被当成滑动以后的那一次点击

      const index = [...ring!.querySelectorAll('button')].indexOf(event.target as HTMLButtonElement);
      const degrees = -turned() - index * 36; // 相邻两张隔 36 度
      turnBy(degrees - Math.round(degrees / 360) * 360);
    }

    moveRef.current = (way) => {
      const buttons = [...ring.querySelectorAll('button')];
      const chosen = buttons.indexOf(document.activeElement as HTMLButtonElement);
      const next = chosen < 0 ? Math.round(-turned() / 36) : chosen + way; // 还没有选过时，先选最前面的一张
      buttons.at(next % buttons.length)?.focus({ preventScroll: true });
    };

    ring.addEventListener('focusin', onFocusIn);
    ring.addEventListener('pointerdown', onPointerDown);
    ring.addEventListener('pointermove', onPointerMove);
    ring.addEventListener('pointerup', release);
    ring.addEventListener('pointercancel', release);
    ring.addEventListener('click', suppressClickAfterDrag, true); // true 表示先于图片自己的点击执行

    return () => {
      cancelAnimationFrame(frame);
      ring.removeEventListener('focusin', onFocusIn);
      ring.removeEventListener('pointerdown', onPointerDown);
      ring.removeEventListener('pointermove', onPointerMove);
      ring.removeEventListener('pointerup', release);
      ring.removeEventListener('pointercancel', release);
      ring.removeEventListener('click', suppressClickAfterDrag, true);
    };
  }, [ringRef]);

  return useCallback((way: number) => moveRef.current(way), []);
}
