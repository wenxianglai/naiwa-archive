import { useEffect, useState } from 'react';
import { SECTIONS } from './sections';
import type { SectionId } from './sections';
import { createTourTransition } from './tourTransition';
import { albumArrivalHold, createPushDetector, PAUSE } from './wheelPush';

const LINE = 16; // 有的浏览器用行来算滚了多远，一行大约这么高，像素

// 开场和分类之间按实际滚动距离播放动画，进入分类后滚轮和触控板每推一下走一节。
// 计算一次推了多远、松手后还有多少惯性，见 wheelPush.ts。
//
// 屏幕很矮时，有的节会比屏幕高。在它里面由浏览器滚，滚到头以后才去另一节。
// 用两个手指放大以后，屏幕上只有一节的一部分，所以和普通的页面一样随意滚，index.css 也不再让它停在一节上。
// 改动以后，用鼠标和触控板各试一遍。
export function useSectionScroll() {
  const [current, setCurrent] = useState<SectionId>(SECTIONS[0].id);
  const [isZoomed, setIsZoomed] = useState(false);
  const [albumPauseUntil, setAlbumPauseUntil] = useState(0);

  useEffect(() => {
    const sections = SECTIONS.map(({ id }) => document.getElementById(id)!);
    const [hero, albums, tour] = sections;
    const stage = hero.parentElement!;
    const view = window.visualViewport!;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    const isPush = createPushDetector();
    const transition = createTourTransition(albums, tour);
    let touching = false;
    let lastScroll = 0; // 页面上一次滚动的时间
    let lastWheel = -Infinity;
    let fastArrivalUntil = 0;
    let returningToAlbums = false;

    function look() {
      const screen = window.innerHeight;
      const tops = sections.map((section) => section.getBoundingClientRect().top);
      const index = tops.filter((top, i) => i > 0 && top <= screen / 2).length; // 屏幕中间是第几节
      const bottom = tops[index + 1] ?? document.documentElement.getBoundingClientRect().bottom;
      return {
        tops,
        index,
        above: -tops[index], // 这一节有多少在屏幕的上面，像素
        below: bottom - screen, // 有多少在屏幕的下面
      };
    }

    function onScroll() {
      lastScroll = performance.now();
      const { index, tops } = look();
      // 停在分类顶端时也能往回慢慢展开，只有圆环合拢以后才开始轮播。
      const free = !reduced.matches && view.scale <= 1.01 && tops[1] >= -1;
      stage.classList.toggle('free-scroll', free);
      if (reduced.matches || view.scale > 1.01) transition.clear();
      else transition.update(tops[1], tops[2], touching);
      setCurrent(free && tops[1] > 1 ? 'hero' : SECTIONS[index].id);
    }

    function onTouchMove(event: TouchEvent) {
      if (event.touches.length !== 1) return finishSwipe();
      touching = true;
      if (stage.classList.contains('free-scroll') && albums.getBoundingClientRect().top > 1) {
        stage.classList.add('swiping-intro');
      }
    }

    function finishSwipe() {
      touching = false;
      stage.classList.remove('swiping-intro');
    }

    function onZoom() {
      setIsZoomed(view.scale > 1.01);
      onScroll();
    }

    function onKeyDown(event: KeyboardEvent) {
      finishSwipe();
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      if (!stage.classList.contains('free-scroll')) return;
      const space = event.key === ' ' && !(event.target instanceof HTMLButtonElement);
      const down = event.key === 'ArrowDown' || event.key === 'PageDown' || (space && !event.shiftKey);
      const up = event.key === 'ArrowUp' || event.key === 'PageUp' || (space && event.shiftKey);
      if (down) {
        const inOpening = albums.getBoundingClientRect().top > 1;
        if (!inOpening && tour.getBoundingClientRect().top > window.innerHeight + 1) return;
        event.preventDefault();
        (inOpening ? albums : tour).scrollIntoView();
      } else if (up && window.scrollY > 1) {
        event.preventDefault();
        hero.scrollIntoView();
      }
    }

    function onWheel(event: WheelEvent) {
      finishSwipe();
      // 按着 Ctrl 是在缩放页面。左右滚的也交给浏览器
      if (event.ctrlKey || view.scale > 1.01 || Math.abs(event.deltaY) <= Math.abs(event.deltaX)) return;

      const delta = event.deltaY * [1, LINE, window.innerHeight][event.deltaMode];
      const isDown = delta > 0;
      const { tops, above, below } = look();
      const gap = event.timeStamp - lastWheel;
      lastWheel = event.timeStamp;
      if (isDown || gap > PAUSE) returningToAlbums = false;
      if (!isDown || event.timeStamp >= fastArrivalUntil) fastArrivalUntil = 0;
      if (!reduced.matches && (isDown ? tops[1] > 1 : tops[1] >= -1)) {
        // 从导览回到分类时，过滤同一次上滑的惯性。下一次上滑才展开圆环。
        if (returningToAlbums && tops[1] <= 1) {
          if (!isPush(delta, event.timeStamp, 'arrived')) {
            event.preventDefault();
            return;
          }
          returningToAlbums = false;
          return;
        }
        isPush(delta, event.timeStamp, 'moving');
        if (isDown) {
          // 触控板最后一帧可能只剩几像素，保留到达前的快滚记录。
          const hold = albumArrivalHold(delta, gap, window.innerHeight);
          if (hold) fastArrivalUntil = Math.max(fastArrivalUntil, event.timeStamp + hold);
          if (delta >= tops[1] - 1) {
            setAlbumPauseUntil(fastArrivalUntil ? performance.now() + 6000 : 0);
            fastArrivalUntil = 0;
          }
        }
        // 部分浏览器限制单次滚动距离。两端都只对齐锚点，照片继续按剩余距离移动。
        const reachesEdge = isDown ? delta >= tops[1] : tops[0] < 0 && delta <= tops[0];
        if (event.cancelable && reachesEdge) {
          event.preventDefault();
          (isDown ? albums : hero).scrollIntoView({ behavior: 'instant' });
        }
        return;
      }
      // 这一节没有盖住整个屏幕，就是还在去另一节的路上。好一会儿没有动，那是停在了两节的中间
      const isOnTheWay = (above < -1 || below < -1) && performance.now() - lastScroll < 300;
      // 浏览器已经在滚的时候拦不住，cancelable 是 false
      const isLeftToBrowser = !event.cancelable || (!isOnTheWay && (isDown ? below : above) > 1);
      // 只消化到达分类后同方向的多余滚动，不影响反向展开和矮屏内的阅读。
      // 是否延长首次展示取决于速度，是否属于同一次滚动取决于手势本身。
      const arrived = isDown && Math.abs(tops[1]) <= 1;
      const moving = isOnTheWay || isLeftToBrowser || (arrived && stage.classList.contains('gathering'));
      const isNext = isPush(delta, event.timeStamp, moving ? 'moving' : arrived ? 'arrived' : 'ready');
      if (isLeftToBrowser) return;

      event.preventDefault();
      if (!isNext) return;
      const next = isDown ? tops.filter((top) => top <= 1).length : tops.filter((top) => top < -1).length - 1;
      returningToAlbums = !isDown && sections[next] === albums;
      sections[next]?.scrollIntoView(); // 平滑地滚过去还是一步到位，由 index.css 里的 scroll-behavior 决定
    }

    window.addEventListener('scroll', onScroll, { passive: true });
    window.addEventListener('touchmove', onTouchMove, { passive: true });
    window.addEventListener('scrollend', finishSwipe);
    window.addEventListener('pointerdown', finishSwipe);
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('wheel', onWheel, { passive: false }); // 不是 passive，才拦得住浏览器自己的滚动
    view.addEventListener('resize', onZoom);
    reduced.addEventListener('change', onScroll);
    onZoom();

    return () => {
      window.removeEventListener('scroll', onScroll);
      window.removeEventListener('touchmove', onTouchMove);
      window.removeEventListener('scrollend', finishSwipe);
      window.removeEventListener('pointerdown', finishSwipe);
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('wheel', onWheel);
      view.removeEventListener('resize', onZoom);
      transition.clear();
      reduced.removeEventListener('change', onScroll);
      stage.classList.remove('free-scroll', 'swiping-intro');
    };
  }, []);

  return { current, isZoomed, albumPauseUntil };
}
