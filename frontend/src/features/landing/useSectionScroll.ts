import { useLayoutEffect, useRef, useState } from 'react';
import type { AlbumControls } from './AlbumsSection';
import { SECTIONS } from './sections';
import type { SectionId } from './sections';
import { createLineupTransition } from './lineupTransition';
import { createTourTransition } from './tourTransition';
import { useHeroTransition } from './useHeroTransition';
import { createAlbumEdge } from './heroSettle';
import { createAlbumBoundary, createPushDetector, PAUSE } from './wheelPush';

const LINE = 16; // 有的浏览器用行来算滚了多远，一行大约这么高，像素

// 开场按实际滚动距离播放动画，分类逐项浏览，走完才翻页。
// 计算一次推了多远、松手后还有多少惯性，见 wheelPush.ts。
//
// 屏幕很矮时，有的节会比屏幕高。在它里面由浏览器滚，滚到头以后才去另一节。
// 用两个手指放大以后，屏幕上只有一节的一部分，所以和普通的页面一样随意滚，index.css 也不再让它停在一节上。
// 改动以后，用鼠标和触控板各试一遍。
export function useSectionScroll(isPhone: boolean) {
  const [current, setCurrent] = useState<SectionId>(SECTIONS[0].id);
  const [isZoomed, setIsZoomed] = useState(false);
  const albumRef = useRef<AlbumControls>(null);
  const [atAlbumEdge] = useState(createAlbumEdge);
  const { navigate, finishFold } = useHeroTransition(isPhone, isZoomed, atAlbumEdge);

  // 与照片转场一起在首屏绘制前接住第一格滚轮和越界惯性。
  useLayoutEffect(() => {
    const sections = SECTIONS.map(({ id }) => document.getElementById(id)!);
    const [hero, albums, tour, lineup] = sections;
    const stage = hero.parentElement!;
    const view = window.visualViewport!;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    const isPush = createPushDetector();
    const enter = stage.querySelector<HTMLElement>('.enter')!;
    const gallery = stage.querySelector<HTMLElement>('.lineup')!;
    const footer = stage.querySelector<HTMLElement>('.landing-footer');
    const tourTransition = createTourTransition(albums, tour);
    const lineupTransition = createLineupTransition(tour, lineup, enter, gallery, footer);
    let touching = false;
    let lastScroll = 0; // 页面上一次滚动的时间
    let lastWheel = -Infinity;
    function albumLimit() {
      return window.scrollY + Math.max(albums.getBoundingClientRect().top, tour.getBoundingClientRect().top - window.innerHeight);
    }
    const boundary = createAlbumBoundary(window.scrollY, albumLimit());
    function syncAlbumPin() {
      stage.classList.toggle('pin-albums', !reduced.matches && view.scale <= 1.01 && boundary.isLocked());
    }
    let holdUp = false;
    let scrollFrame = 0;
    let scrollTimer = 0;
    let scrollGoal: number | null = null;
    let travelDirection = 0;
    let lastWidth = window.innerWidth;
    let swipe: { x: number; y: number; direction: number } | undefined;

    function stopSectionScroll() {
      if (scrollFrame) {
        cancelAnimationFrame(scrollFrame);
        scrollFrame = 0;
      }
      window.clearTimeout(scrollTimer);
      scrollTimer = 0;
      scrollGoal = null;
      travelDirection = 0;
      stage.classList.remove('paging-scroll');
    }

    function scrollToSection(section: HTMLElement, instant = false) {
      if (section === tour || section === lineup) {
        boundary.allowExit();
        syncAlbumPin();
      }
      const maxScroll = Math.max(0, document.documentElement.scrollHeight - window.innerHeight);
      const rawTop = section === albums
        ? Math.max(section.getBoundingClientRect().top, tour.getBoundingClientRect().top - window.innerHeight)
        : section.getBoundingClientRect().top;
      const target = Math.min(maxScroll, Math.max(0, Math.round(window.scrollY + rawTop)));
      const from = window.scrollY;
      const distance = Math.abs(target - from);
      // 已在向同一目标平滑滚动时，沿用当前进度，避免连按重置速度。
      if (!instant && !reduced.matches && scrollFrame && scrollGoal !== null && Math.abs(scrollGoal - target) <= 1) {
        return;
      }
      stopSectionScroll();
      if (instant || reduced.matches || distance < 1) {
        window.scrollTo({ top: target, behavior: 'instant' });
        onScroll();
        return;
      }
      scrollGoal = target;
      travelDirection = Math.sign(target - from);
      stage.classList.add('paging-scroll');
      const duration = Math.min(480, 260 + 50 * Math.sqrt(distance / Math.max(1, window.innerHeight)));
      let start = 0;
      let settled = false;
      function finish() {
        if (settled) return;
        settled = true;
        if (scrollFrame) {
          cancelAnimationFrame(scrollFrame);
          scrollFrame = 0;
        }
        window.clearTimeout(scrollTimer);
        scrollTimer = 0;
        if (target > albumLimit() + 1) {
          boundary.allowExit();
          syncAlbumPin();
        }
        window.scrollTo({ top: target, behavior: 'instant' });
        scrollGoal = null;
        travelDirection = 0;
        onScroll();
        let cleared = false;
        const clear = () => {
          if (cleared) return;
          cleared = true;
          if (!scrollFrame) stage.classList.remove('paging-scroll');
        };
        requestAnimationFrame(clear);
        window.setTimeout(clear, 50);
      }
      function step(now: number) {
        if (!start) start = now;
        const elapsed = Math.max(0, now - start);
        if (elapsed >= duration) return finish();
        const remaining = (1 - elapsed / duration) ** 3;
        window.scrollTo({ top: target + (from - target) * remaining, behavior: 'instant' });
        scrollFrame = requestAnimationFrame(step);
      }
      scrollFrame = requestAnimationFrame(step);
      scrollTimer = window.setTimeout(finish, duration + 120);
    }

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
      if (tops[0] >= -1) albumRef.current?.reset();
      const free = !reduced.matches && view.scale <= 1.01 && (tops[1] >= -4 || tops[2] >= window.innerHeight - 4);
      stage.classList.toggle('snap-scroll', !free);
      syncAlbumPin();
      if (reduced.matches || view.scale > 1.01) {
        tourTransition.clear();
        lineupTransition.clear();
      } else {
        const tailBottom = (footer ?? gallery).getBoundingClientRect().bottom;
        if (tops[3] < window.innerHeight - 1) {
          tourTransition.clear();
          lineupTransition.update(tops[2], tops[3], tailBottom, window.innerHeight, touching);
        } else if (tops[2] > 1) {
          lineupTransition.clear();
          tourTransition.update(tops[1], tops[2], touching);
        } else if (lineupTransition.isActive()) {
          tourTransition.update(tops[1], tops[2], touching);
          lineupTransition.update(tops[2], tops[3], tailBottom, window.innerHeight, touching);
        } else {
          lineupTransition.update(tops[2], tops[3], tailBottom, window.innerHeight, touching);
          tourTransition.update(tops[1], tops[2], touching);
        }
      }
      const next = free && !atAlbumEdge(tops[1]) ? 'hero' : SECTIONS[index].id;
      // 收拢结束的同一帧就要切换图层。等导航重新渲染会闪回一帧开场飞图。
      stage.classList.toggle('past-hero', next !== 'hero');
      setCurrent(next);
    }

    // 矮屏先让用户读到这一节的边缘，再切换合集。留出 4px 容差兼容高分屏缩放的亚像素取整。
    function atAlbums(tops: number[], down: boolean) {
      const slop = Math.max(4, tops[1] + 2);
      return atAlbumEdge(tops[1]) && tops[2] >= window.innerHeight - 4
        && (down ? tops[2] <= window.innerHeight + slop : tops[1] >= -4);
    }

    function onTouchStart(event: TouchEvent) {
      stopSectionScroll();
      swipe = undefined;
      if (event.touches.length !== 1 || view.scale > 1.01) return;
      const { tops } = look();
      if (!atAlbums(tops, true) && !atAlbums(tops, false)) return;
      const finger = event.touches[0];
      swipe = { x: finger.clientX, y: finger.clientY, direction: 0 };
    }

    function onAlbumMove(event: TouchEvent) {
      if (!swipe || !event.cancelable || event.touches.length !== 1) return;
      if (swipe.direction) return event.preventDefault();
      const dx = swipe.x - event.touches[0].clientX;
      const dy = swipe.y - event.touches[0].clientY;
      const direction = Math.sign(dy);
      if (Math.abs(dy) <= Math.abs(dx) || !atAlbums(look().tops, dy > 0)
        || (dy < 0 && !albumRef.current?.canStep(direction))) {
        swipe = undefined;
        return;
      }
      event.preventDefault();
      if (Math.abs(dy) >= 32) swipe.direction = direction;
    }

    function onTouchMove(event: TouchEvent) {
      if (event.touches.length !== 1) return finishSwipe();
      if (event.defaultPrevented) return;
      touching = true;
      if (!stage.classList.contains('snap-scroll') && albums.getBoundingClientRect().top > 1) {
        stage.classList.add('swiping-intro');
      }
    }

    // 手指离开后再换图，避免触摸目标被移除后，剩余的滑动带走整页。
    function onTouchEnd() {
      if (swipe?.direction && !stage.classList.contains('gathering')) advance(swipe.direction);
      swipe = undefined;
    }

    function finishSwipe() {
      swipe = undefined;
      touching = false;
      stage.classList.remove('swiping-intro');
    }

    function onZoom() {
      const resized = window.innerWidth !== lastWidth;
      lastWidth = window.innerWidth;
      if (resized) {
        stopSectionScroll();
        tourTransition.clear();
        lineupTransition.clear();
      }
      setIsZoomed(view.scale > 1.01);
      onScroll();
    }

    function onKeyDown(event: KeyboardEvent) {
      finishSwipe();
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey) return;
      if (view.scale > 1.01) return;
      const space = (event.key === ' ' || event.code === 'Space') && !(event.target instanceof HTMLButtonElement);
      const down = event.key === 'ArrowDown' || event.key === 'PageDown' || (space && !event.shiftKey);
      const up = event.key === 'ArrowUp' || event.key === 'PageUp' || (space && event.shiftKey);
      if (!down && !up) return;
      const direction = down ? 1 : -1;
      const { tops, above, below } = look();
      if (atAlbums(tops, down) && (down || event.repeat || albumRef.current?.canStep(direction))) {
        event.preventDefault();
        if (event.repeat) return;
        if (stage.classList.contains('gathering')) {
          if (down && finishFold.current) {
            finishFold.current(() => {
              if (atAlbums(look().tops, true)) advance(1);
            }, true);
          } else {
            advance(direction);
          }
          return;
        }
        advance(direction);
        return;
      }
      if (tops[1] < -1 || reduced.matches) {
        const isOnTheWay = Boolean(scrollFrame) || ((above < -1 || below < -1) && performance.now() - lastScroll < 300);
        if (!isOnTheWay && (down ? below : above) > 4) return;
        event.preventDefault();
        if (event.repeat) return;
        const next = down ? tops.filter((top) => top <= 4).length : tops.filter((top) => top < -4).length - 1;
        if (sections[next]) scrollToSection(sections[next]);
        return;
      }
      if (down) {
        const inOpening = albums.getBoundingClientRect().top > 1;
        if (!inOpening && tour.getBoundingClientRect().top > window.innerHeight + 1) return;
        event.preventDefault();
        if (inOpening) {
          navigate.current?.('albums');
          scrollToSection(albums);
        } else advance(1);
      } else if (up && window.scrollY > 1) {
        event.preventDefault();
        navigate.current?.('hero');
        scrollToSection(hero);
      }
    }

    function advance(direction: number) {
      const controls = albumRef.current;
      if (!controls) return;
      if (controls.canStep(direction)) controls.step(direction);
      else if (direction > 0) scrollToSection(tour);
    }

    function onWheel(event: WheelEvent) {
      finishSwipe();
      if (event.ctrlKey || view.scale > 1.01 || !event.deltaY) return;

      const delta = event.deltaY * [1, LINE, window.innerHeight][event.deltaMode];
      const isDown = delta > 0;
      const { tops, above, below } = look();
      const arrived = atAlbums(tops, isDown);
      const direction = isDown ? 1 : -1;
      const leavingByScroll = Boolean(scrollFrame) && travelDirection === direction
        && scrollGoal !== null && (direction > 0 ? scrollGoal > albumLimit() + 1 : scrollGoal < albumLimit() - 1);
      // 斜滑仍交给浏览器，但记住向下的分量，防止同一次滑动转为竖直后跳到第二项。
      if (Math.abs(event.deltaY) <= Math.abs(event.deltaX)) {
        if (event.cancelable && !leavingByScroll && arrived && (isDown || albumRef.current?.canStep(direction))
          && (Math.abs(event.deltaY) >= 4 || Math.abs(event.deltaX) <= Math.abs(event.deltaY) * 2.5)) {
          event.preventDefault();
        }
        if (delta > 0 && tops[1] >= -1) isPush(delta, event.timeStamp, 'moving');
        return;
      }
      const gap = event.timeStamp - lastWheel;
      lastWheel = event.timeStamp;
      if (isDown || gap > PAUSE) holdUp = false;
      if (!leavingByScroll && arrived && (isDown || (event.cancelable && albumRef.current?.canStep(direction)))) {
        if (event.cancelable) event.preventDefault();
        // 回摆后仍能滚回锚点，避免只有上滑生效，几次往返就退出分类。
        if (isDown && delta <= tops[1]) {
          if (event.cancelable) {
            window.scrollTo({ top: Math.min(albumLimit(), window.scrollY + delta), behavior: 'instant' });
          }
          return;
        }
        if (isDown && tops[1] > 1 && event.cancelable) scrollToSection(albums, true);
        const fold = isDown ? finishFold.current : null;
        const moving = Boolean(scrollFrame) || (!isDown && (!event.cancelable || stage.classList.contains('gathering')));
        if (isPush(delta, event.timeStamp, fold ? 'folding' : moving ? 'moving' : 'arrived')) {
          if (fold) {
            fold(() => {
              if (atAlbums(look().tops, true) && albumRef.current?.canStep(1)) advance(1);
            });
          } else advance(direction);
          holdUp = !isDown;
        }
        return;
      }
      if (!reduced.matches && (isDown ? tops[1] > 1 : tops[1] >= -1)) {
        stopSectionScroll();
        // 从导览回到分类时，过滤同一次上滑的惯性。下一次上滑才展开圆环。
        if (holdUp && tops[1] <= 1) {
          if (!isPush(delta, event.timeStamp, 'arrived')) {
            event.preventDefault();
            return;
          }
          holdUp = false;
          return;
        }
        // 部分浏览器限制单次滚动距离。两端都只对齐锚点，照片继续按剩余距离移动。
        const reachesEdge = isDown ? delta >= tops[1] : tops[0] < 0 && delta <= tops[0];
        isPush(delta, event.timeStamp, isDown && reachesEdge && event.cancelable ? 'arrived' : 'moving');
        if (event.cancelable && reachesEdge) {
          event.preventDefault();
          scrollToSection(isDown ? albums : hero, true);
        }
        return;
      }
      // 这一节没有盖住整个屏幕，就是还在去另一节的路上。好一会儿没有动，那是停在了两节的中间
      const isOnTheWay = Boolean(scrollFrame) || ((above < -1 || below < -1) && performance.now() - lastScroll < 300);
      if (!isOnTheWay) travelDirection = 0;
      const reversingTravel = isOnTheWay && travelDirection !== 0 && direction === -travelDirection;
      // 浏览器已经在滚的时候拦不住，cancelable 是 false。留 4px 容差避免缩放取整误判为节内滚动。
      const isLeftToBrowser = !event.cancelable || (!isOnTheWay && (isDown ? below : above) > 4);
      // 到达最后一项后，仍需下一次独立滚动才能离开分类。
      const moving = (isOnTheWay && !reversingTravel) || isLeftToBrowser || (arrived && stage.classList.contains('gathering'));
      const isNext = isPush(delta, event.timeStamp, moving ? 'moving' : arrived ? 'arrived' : 'ready');
      if (isLeftToBrowser) return;

      event.preventDefault();
      if (!isNext) return;
      const next = isDown ? tops.filter((top) => top <= 4).length : tops.filter((top) => top < -4).length - 1;
      holdUp = !isDown && sections[next] === albums;
      if (sections[next]) scrollToSection(sections[next]); // 平滑地滚过去还是一步到位，由 index.css 里的 scroll-behavior 决定
    }

    // 在开场动画取样前检查实际位置，覆盖没有对应滚轮事件的惯性位移。
    function guardAlbums(event: Event) {
      if (event.target !== document) return;
      const edge = albumLimit();
      if (view.scale > 1.01 || (scrollGoal !== null && scrollGoal > edge + 1)) boundary.allowExit();
      const top = boundary.constrain(window.scrollY, edge);
      syncAlbumPin();
      if (top !== window.scrollY) window.scrollTo({ top, behavior: 'instant' });
    }

    function onNavigation(event: MouseEvent) {
      if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      if (!(event.target instanceof Element)) return;
      const href = event.target.closest('a')?.getAttribute('href');
      const target = href ? sections.find((section) => `#${section.id}` === href) : undefined;
      if (!target) return;
      event.preventDefault();
      if (window.location.hash !== href) window.history.pushState(null, '', href);
      if (target === hero || target === albums) navigate.current?.(target === hero ? 'hero' : 'albums');
      scrollToSection(target);
    }

    function onFocus(event: FocusEvent) {
      if (event.target instanceof Node && (tour.contains(event.target) || lineup.contains(event.target) || footer?.contains(event.target))) {
        boundary.allowExit();
        syncAlbumPin();
      }
    }

    function onHistory() {
      if (location.hash === '#tour' || location.hash === '#lineup') {
        boundary.allowExit();
        syncAlbumPin();
      }
    }

    function onScrollEnd() {
      if (scrollFrame) return;
      travelDirection = 0;
      stage.classList.remove('paging-scroll');
      finishSwipe();
      boundary.cancelExit();
      syncAlbumPin();
    }

    onHistory();
    window.addEventListener('click', onNavigation);
    window.addEventListener('focusin', onFocus);
    window.addEventListener('popstate', onHistory);
    window.addEventListener('scroll', guardAlbums, { capture: true, passive: true });
    window.addEventListener('scroll', onScroll, { passive: true });
    albums.addEventListener('touchstart', onTouchStart, { passive: true });
    albums.addEventListener('touchmove', onAlbumMove, { passive: false });
    window.addEventListener('touchmove', onTouchMove, { passive: true });
    window.addEventListener('touchend', onTouchEnd);
    window.addEventListener('touchcancel', finishSwipe);
    window.addEventListener('scrollend', onScrollEnd);
    window.addEventListener('pointerdown', finishSwipe);
    window.addEventListener('keydown', onKeyDown);
    window.addEventListener('wheel', onWheel, { passive: false }); // 不是 passive，才拦得住浏览器自己的滚动
    window.addEventListener('resize', onZoom);
    view.addEventListener('resize', onZoom);
    reduced.addEventListener('change', onScroll);
    onZoom();

    return () => {
      window.removeEventListener('click', onNavigation);
      window.removeEventListener('focusin', onFocus);
      window.removeEventListener('popstate', onHistory);
      window.removeEventListener('scroll', guardAlbums, true);
      window.removeEventListener('scroll', onScroll);
      albums.removeEventListener('touchstart', onTouchStart);
      albums.removeEventListener('touchmove', onAlbumMove);
      window.removeEventListener('touchmove', onTouchMove);
      window.removeEventListener('touchend', onTouchEnd);
      window.removeEventListener('touchcancel', finishSwipe);
      window.removeEventListener('scrollend', onScrollEnd);
      window.removeEventListener('pointerdown', finishSwipe);
      window.removeEventListener('keydown', onKeyDown);
      window.removeEventListener('wheel', onWheel);
      window.removeEventListener('resize', onZoom);
      view.removeEventListener('resize', onZoom);
      stopSectionScroll();
      tourTransition.clear();
      lineupTransition.clear();
      reduced.removeEventListener('change', onScroll);
      stage.classList.remove('snap-scroll', 'swiping-intro', 'past-hero', 'paging-scroll', 'pin-albums');
    };
  }, [navigate, finishFold, atAlbumEdge]);

  return { current, isZoomed, albumRef };
}
