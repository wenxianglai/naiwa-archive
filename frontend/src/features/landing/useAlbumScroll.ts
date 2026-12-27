import type { RefObject } from 'react';
import { useCallback, useEffect, useRef } from 'react';

// 首页的分类：滚一次换一个合集。
//
// 这一节有好几屏高，里面的 .pin 一直停在屏幕上（position: sticky），所以滚动时画面不动，只换合集。
// 每个合集在这几屏里有一个停靠点（.halt）。
//
// 换合集有两种方式：
//   滚轮、触控板、手指和按键，不管滚多远，一次只换一个。停下来以后，页面回到它的停靠点，
//     下一次才有地方滚。到了头或尾，再滚就离开这一节
//   其他情况，例如拖滚动条、点顶栏的链接，离哪个停靠点近就换到哪个，页面留在滚到的地方
//
// 麻烦的是第一种。触控板和手指松开以后，页面还会自己滚一段，这段惯性既不能算新的一次，
// 也不能把这一节推出屏幕。例如在触控板上用力一滑：
//   先换到下一个合集，isSpent 和 mustStay 都变成 true，后面越来越慢的惯性就不再换
//   惯性快把这一节推出屏幕，或者已经推出去了，onScroll 就让页面跳回来
//   停下来以后，waitForStop 让页面回到停靠点，等下一次
// 改动以后，用鼠标、触控板和手机各试一遍。

// count 是合集的数量，换合集时调用 onChange(第几个)。返回一个函数，点合集的名称时用它换过去
export function useAlbumScroll(
  sectionRef: RefObject<HTMLElement | null>,
  count: number,
  onChange: (album: number) => void,
): (next: number) => void {
  const onChangeRef = useRef(onChange);
  onChangeRef.current = onChange;

  const goToRef = useRef<(next: number) => void>(() => {});

  useEffect(() => {
    const section = sectionRef.current;
    if (!section) return;

    let album = 0; // 现在是第几个合集，从 0 数起
    let changedAt = 0; // 上一次换合集的时间
    let stopTimer = 0; // 等滚动停下来
    let pinnedLength = 0; // 停在屏幕上时，最后一个停靠点的位置，没停住时是 0。onResize 靠它看出这一节的高度变了

    // 正在进行的这一次滚动
    let isOneByOne = false; // 属于第一种，一次只换一个
    let direction = 1; // 1 往下，-1 往上
    let isTouching = false; // 手指还按着
    let isSpent = false; // 已经换过了，或者正从别处滚进来，不能再换
    let mustStay = false; // 这一节停在屏幕上了，剩下的惯性不能把它推出去

    function measure() {
      const { top } = section!.getBoundingClientRect();
      const scrolled = -top; // 滚进这一节多远
      const halts = [...section!.querySelectorAll<HTMLElement>('.halt')].map((halt) =>
        Math.floor(halt.getBoundingClientRect().top - top),
      );
      const distances = halts.map((halt) => Math.abs(halt - scrolled));
      return {
        scrolled,
        halts,
        nearest: distances.indexOf(Math.min(...distances)),
        isPinned: scrolled > -2 && scrolled < (halts.at(-1) ?? 0) + 2, // 正停在屏幕上
      };
    }

    function change(next: number) {
      if (next === album || next < 0 || next >= count) return;
      album = next;
      changedAt = performance.now();
      onChangeRef.current(album);
    }

    // 整个页面设了平滑滚动，这里要一步到位
    function jump(distance: number) {
      window.scrollBy({ top: distance, behavior: 'instant' });
    }

    // 把页面放回当前合集的停靠点，下一次才有地方滚。这一节停在屏幕上，所以看不出来
    function returnToHalt() {
      const { scrolled, halts, isPinned } = measure();
      if (!halts.length) return;
      const distance = halts[album] - scrolled;
      if (isPinned && scrolled >= halts[0] && Math.abs(distance) > 1) jump(distance);
    }

    // 换到下一个或上一个。没有了就放行：先跳到头或尾的停靠点，再滚就离开这一节。
    // 不跳的话，要滚完剩下的一段才出得去，看上去像没反应
    function changeByOne() {
      const next = album + direction;
      const hasNext = next >= 0 && next < count;
      isSpent = hasNext;
      mustStay = hasNext;
      if (hasNext) change(next);
      else returnToHalt();
    }

    // 等滚动停下来。换过以后至少等半秒，这样迟到的最后一下不会把这一节推出屏幕。
    // 手机卡住时，滚动的消息也会迟到，所以再等一帧
    function waitForStop() {
      window.clearTimeout(stopTimer);
      const timer = window.setTimeout(() => {
        requestAnimationFrame(() => {
          if (timer !== stopTimer || isTouching) return;
          const { nearest, isPinned } = measure();
          if (!isPinned) change(nearest);
          else if (isOneByOne) returnToHalt();
          isOneByOne = false;
        });
      }, Math.max(160, changedAt + 500 - performance.now()));
      stopTimer = timer;
    }

    function onScroll() {
      const { scrolled, halts, nearest, isPinned } = measure();
      if (!halts.length) return;
      pinnedLength = isPinned ? (halts.at(-1) ?? 0) : 0;
      waitForStop();
      if (!isOneByOne) {
        change(nearest);
        return;
      }

      // 已经换过了，剩下的惯性快把这一节推出屏幕，或者已经推出去了，就跳回去：往下滚时跳到倒数第二个停靠点，
      // 往上滚时跳到第二个，从那里到这一节的边上还有很长一段。手指还按着时不跳
      if (!isSpent) return;
      if (isPinned) mustStay = true;
      if (isTouching) return;
      const back = direction > 0 ? halts[halts.length - 2] : halts[1];
      const isLeaving = scrolled > halts[0] && (scrolled - back) * direction > window.innerHeight * 0.6;
      if (isPinned ? isLeaving : mustStay) jump(back - scrolled);
    }

    // 滚轮和触控板：停一下再滚，才算新的一次。一直不停地滚，每半秒换一个，越来越慢的惯性不算
    let lastWheel = 0; // 上一次收到滚轮事件的时间
    let wheelTotal = 0; // 这一次一共滚了多远
    let wheelPeak = 0; // 这一次最快的一下滚了多远

    function onWheel(event: WheelEvent) {
      const now = event.timeStamp;
      const size = Math.abs(event.deltaY);
      const newDirection = Math.sign(event.deltaY);
      if (!size || event.ctrlKey) return; // 按着 Ctrl 是在缩放页面

      if (now - lastWheel > 150 || newDirection !== direction) {
        isSpent = false;
        mustStay = false;
        wheelTotal = 0;
        wheelPeak = 0;
      }
      lastWheel = now;
      direction = newDirection;
      wheelTotal += size;
      wheelPeak = Math.max(wheelPeak, size);
      isOneByOne = true;
      waitForStop();

      // 从别处滚进来的这一次，先停在进来时的那一个
      if (!measure().isPinned) {
        isSpent = true;
        changedAt = now;
        return;
      }
      // 只碰了一下（不到 30）不算，慢到最快时的一半以下也不算，那是惯性
      const isFast = wheelTotal >= 30 && size >= wheelPeak / 2;
      if (isFast && now - changedAt > (isSpent ? 500 : 300)) changeByOne();
    }

    // 手指：每滑一次换一个。左右滑是在转圆环
    let touchStart: { x: number; y: number } | null = null; // 手指按下的位置

    function onTouch(event: Event) {
      if (!(event instanceof TouchEvent)) return;
      const touch = event.changedTouches[0];
      if (!touch) return;
      const { clientX: x, clientY: y } = touch;
      isTouching = event.touches.length > 0;
      isOneByOne = true;
      waitForStop();

      if (event.type === 'touchstart') {
        touchStart = { x, y };
        mustStay = false;
        isSpent = !measure().isPinned;
        if (!isSpent) returnToHalt();
        return;
      }

      if (!touchStart) return;
      const up = touchStart.y - y;
      if (Math.abs(up) < 30) return;
      direction = Math.sign(up);
      const isVertical = Math.abs(up) > Math.abs(touchStart.x - x);
      if (!isSpent && event.touches.length < 2 && isVertical) changeByOne();
    }

    // 这一节还没停在屏幕上时，页面先滚过来
    function goTo(next: number) {
      const { scrolled, halts, isPinned } = measure();
      if (!halts.length) return;
      isOneByOne = true;
      isSpent = false;
      change(next);
      waitForStop();
      const isInstant = isPinned || window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      window.scrollBy({ top: halts[next] - scrolled, behavior: isInstant ? 'instant' : 'smooth' });
    }

    goToRef.current = goTo;

    // 键盘：按一次换一个，按住不放时每 0.3 秒换一个。到了头和尾，按键照常滚动页面
    function onKey(event: KeyboardEvent) {
      const keys: Record<string, number> = {
        ArrowDown: 1,
        PageDown: 1,
        ArrowUp: -1,
        PageUp: -1,
        ' ': event.shiftKey ? -1 : 1,
      };
      const way = keys[event.key];
      if (!way || event.ctrlKey || event.altKey || event.metaKey) return;
      // 空格是在按这个按钮
      if (event.key === ' ' && event.target instanceof Element && event.target.closest('button')) return;

      const next = album + way;
      const isTooSoon = event.repeat && event.timeStamp - changedAt < 300;
      const hasNext = next >= 0 && next < count;
      if (!(hasNext || isTooSoon) || !measure().isPinned) return;
      event.preventDefault();
      if (!isTooSoon) goTo(next);
    }

    // 窗口大小变了，这一节的高度也跟着变，还停在原来的合集上
    function onResize() {
      const { scrolled, halts } = measure();
      const last = halts.at(-1) ?? 0;
      if (!pinnedLength || pinnedLength === last) return;
      isOneByOne = true;
      pinnedLength = last;
      waitForStop();
      jump(halts[album] - scrolled);
    }

    // 手指按着的登录卡片会在滑动中消失，后面的事件只发给它自己，所以要在按着的地方听
    const activeTouchTargets = new Set<EventTarget>();
    function onTouchStart(event: TouchEvent) {
      const target = event.target;
      if (target && !activeTouchTargets.has(target)) {
        activeTouchTargets.add(target);
        for (const type of ['touchmove', 'touchend', 'touchcancel']) {
          target.addEventListener(type, onTouch, { passive: true });
        }
      }
      onTouch(event);
    }

    // 点了链接，页面自己滚过去，属于第二种
    function onLinkClick(event: MouseEvent) {
      if (event.target instanceof Element && event.target.closest('a')) {
        isOneByOne = false;
      }
    }

    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('resize', onResize);
    window.addEventListener('keydown', onKey);
    window.addEventListener('wheel', onWheel, { passive: true });
    window.addEventListener('touchstart', onTouchStart, { passive: true });
    window.addEventListener('click', onLinkClick);

    onScroll(); // 刷新页面以后，浏览器会回到原来的位置

    return () => {
      window.clearTimeout(stopTimer);
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('resize', onResize);
      window.removeEventListener('keydown', onKey);
      window.removeEventListener('wheel', onWheel);
      window.removeEventListener('touchstart', onTouchStart);
      window.removeEventListener('click', onLinkClick);
      for (const target of activeTouchTargets) {
        for (const type of ['touchmove', 'touchend', 'touchcancel']) {
          target.removeEventListener(type, onTouch);
        }
      }
    };
  }, [sectionRef, count]);

  return useCallback((next: number) => goToRef.current(next), []);
}
