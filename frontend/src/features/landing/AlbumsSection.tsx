import type { CSSProperties, MouseEvent as ReactMouseEvent, Ref } from 'react';
import { useEffect, useImperativeHandle, useLayoutEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { Link } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { Artwork } from '../../components/Artwork';
import {
  cardShufflePose,
  cardSwitchShufflePose,
  computeStackRanks,
  formatCardTransform,
  interpolateCardPose,
  ringCardPose,
  SHUFFLE_CRUISE_MS,
  SHUFFLE_CYCLE_MS,
  SHUFFLE_INITIAL_DELAY_MS,
  SHUFFLE_UNWIND_MS,
  SWITCH_SHUFFLE_MS,
  SWITCH_SWAP_MS,
  type CardPose,
} from './albumShuffle';
import { createWaveState, stepWave, tickRowPos, tickVisual, tickWaveWeight, type WaveState } from './albumWave';
import { NextArrow } from './NextArrow';
import { useArrowKeys } from './useArrowKeys';
import { rotation, useRing } from './useRing';

const tenPictures = (kind: string) =>
  Array.from({ length: 10 }, (_, i) => `/images/ring-${kind}-${i + 1}.webp`);

// 可以选的合集，以及圆环上的十张图片
const ALBUMS = [
  { label: '经典原图', pictures: tenPictures('classic') },
  { label: '抽象梗图', pictures: tenPictures('meme') },
  { label: '二创艺术', pictures: tenPictures('fanart') },
  { label: '形态变体', pictures: tenPictures('variant') },
  { label: '场景艺术', pictures: tenPictures('scene') },
  // 最后一项是登录卡片，背后的圆环上，前五个合集各有两张
  {
    label: '查看分类',
    pictures: [
      '/images/ring-classic-2.webp',
      '/images/ring-meme-2.webp',
      '/images/ring-fanart-1.webp',
      '/images/ring-variant-2.webp',
      '/images/ring-scene-2.webp',
      '/images/ring-classic-5.webp',
      '/images/ring-meme-5.webp',
      '/images/ring-fanart-2.webp',
      '/images/ring-variant-5.webp',
      '/images/ring-scene-5.webp',
    ],
  },
] as const;

// 名称的颜色。第一个是选中的，后面离它越远越浅。有几个名称，就要有几种颜色
const ALBUM_COLORS = ['#1D1D1F', '#737377', '#9A9A9F', '#BCBCC1', '#CFCFD4', '#DEDEE2'];

const SLICES = [0, 1, 2];
const DESKTOP_TICK_COUNT = 9 * ALBUMS.length;
const PHONE_TICK_COUNT = 6 * ALBUMS.length;

export type AlbumControls = {
  canStep: (direction: number) => boolean;
  step: (direction: number) => void;
  reset: () => void;
};

export function AlbumsSection({ isPhone, isCurrent, ref }: {
  isPhone: boolean;
  isCurrent: boolean;
  ref: Ref<AlbumControls>;
}) {
  const ringRef = useRef<HTMLDivElement | null>(null);
  const pickedRef = useRef<HTMLButtonElement | null>(null);
  const ticksRef = useRef<HTMLDivElement | null>(null);
  const waveRef = useRef<WaveState>(createWaveState(0));
  const hoverRef = useRef<number | null>(null);
  const rafRef = useRef(0);
  const lastTimeRef = useRef(0);
  const albumRef = useRef(0);
  const isCurrentRef = useRef(isCurrent);
  const perRowRef = useRef(isPhone ? 6 : 9);
  const preloadedRef = useRef<Map<string, HTMLImageElement>>(new Map());
  const lastTickWeightsRef = useRef<number[]>([]);
  const reducedMotionRef = useRef<MediaQueryList | null>(null);
  const fineHoverRef = useRef<MediaQueryList | null>(null);
  const shuffleStateRef = useRef<{
    timer: number;
    raf: number;
    mode: 'idle' | 'shuffling' | 'switching' | 'unwinding';
    startTime: number;
    ringAngle: number;
    depth: number;
    cardWidth: number;
    ranks: number[];
    lastPoses: CardPose[];
  }>({
    timer: 0,
    raf: 0,
    mode: 'idle',
    startTime: 0,
    ringAngle: 0,
    depth: 300,
    cardWidth: 180,
    ranks: [],
    lastPoses: [],
  });
  const pendingSwitchRef = useRef<{
    fromPoses: CardPose[];
    ringAngle: number;
    depth: number;
    cardWidth: number;
    ranks: number[];
  } | null>(null);
  const ringHoveredRef = useRef(false);
  const ringDraggingRef = useRef(false);
  const ringFocusedRef = useRef(false);
  const [album, setAlbum] = useState(0);
  const [shownIndex, setShownIndex] = useState(0);
  const [switching, setSwitching] = useState(false);
  const shownIndexRef = useRef(0);
  const switchingRef = useRef(false);
  albumRef.current = album;
  shownIndexRef.current = shownIndex;
  switchingRef.current = switching;
  isCurrentRef.current = isCurrent;
  perRowRef.current = isPhone ? 6 : 9;
  const [picked, setPicked] = useState<{ index: number; x: number; y: number } | null>(null);
  const [exitingLogin, setExitingLogin] = useState(false);
  const [closingPicked, setClosingPicked] = useState<{ src: string; x: number; y: number; key: number } | null>(null);
  const [outgoingPicked, setOutgoingPicked] = useState<{ src: string; x: number; key: number } | null>(null);
  const wasShowingLoginRef = useRef(false);
  const ghostKeyRef = useRef(0);
  const exitTimersRef = useRef<{ login?: number; close?: number; outgoing?: number }>({});

  const prefersReducedMotion = () => {
    reducedMotionRef.current ??= window.matchMedia('(prefers-reduced-motion: reduce)');
    return reducedMotionRef.current.matches;
  };
  const supportsFineHover = () => {
    fineHoverRef.current ??= window.matchMedia('(hover: hover) and (pointer: fine)');
    return fineHoverRef.current.matches;
  };

  const { label, pictures } = ALBUMS[shownIndex];
  const nameOf = (index: number) => `${label}，第 ${index + 1} 张`;
  const isLastAlbum = album === ALBUMS.length - 1;
  const isLastAlbumRef = useRef(isLastAlbum);
  const pickedStateRef = useRef(picked);
  isLastAlbumRef.current = isLastAlbum;
  pickedStateRef.current = picked;

  function canRunShuffle() {
    return (
      isCurrentRef.current
      && !isLastAlbumRef.current
      && pickedStateRef.current === null
      && !switchingRef.current
      && !prefersReducedMotion()
      && !ringHoveredRef.current
      && !ringDraggingRef.current
      && !ringFocusedRef.current
    );
  }

  function stopShuffleHard(preserveTransforms = false) {
    const state = shuffleStateRef.current;
    if (state.timer) {
      window.clearTimeout(state.timer);
      state.timer = 0;
    }
    if (state.raf) {
      cancelAnimationFrame(state.raf);
      state.raf = 0;
    }
    state.mode = 'idle';
    state.lastPoses = [];
    const ring = ringRef.current;
    if (!ring) return;
    const deal = ring.querySelector<HTMLElement>('.deal');
    if (deal) delete deal.dataset.shuffling;
    if (!preserveTransforms) {
      const spin = ring.querySelector('.spin');
      if (spin) {
        for (const child of spin.children) {
          (child as HTMLElement).style.transform = '';
        }
      }
    }
  }

  function startShuffleCycle() {
    if (!canRunShuffle()) return;
    const ring = ringRef.current;
    if (!ring) return;
    const stage = ring.closest('.stage');
    if (stage?.classList.contains('gathering')) {
      scheduleShuffle(150);
      return;
    }
    const tilt = ring.querySelector<HTMLElement>('.tilt');
    const dial = ring.querySelector<HTMLElement>('.dial');
    const deal = ring.querySelector<HTMLElement>('.deal');
    const spin = ring.querySelector<HTMLElement>('.spin');
    if (!tilt || !dial || !deal || !spin) return;
    const cards = Array.from(spin.children) as HTMLElement[];
    if (!cards.length) return;

    const state = shuffleStateRef.current;
    if (state.timer) {
      window.clearTimeout(state.timer);
      state.timer = 0;
    }
    if (state.raf) {
      cancelAnimationFrame(state.raf);
      state.raf = 0;
    }

    deal.dataset.shuffling = 'true';
    const ringAngle = rotation(dial) + rotation(deal) + rotation(spin);
    const parsedDepth = -new DOMMatrix(getComputedStyle(tilt).transform).m43;
    const depth = Number.isFinite(parsedDepth) && parsedDepth > 0 ? parsedDepth : 300;
    const firstImg = ring.querySelector('img');
    const cardWidth = (firstImg ? parseFloat(getComputedStyle(firstImg).width) : 0) || 180;
    const ranks = computeStackRanks(cards.length, ringAngle);

    state.mode = 'shuffling';
    state.startTime = 0;
    state.ringAngle = ringAngle;
    state.depth = depth;
    state.cardWidth = cardWidth;
    state.ranks = ranks;
    state.lastPoses = cards.map((_, i) => ringCardPose(i, cards.length, depth));

    const tick = (now: number) => {
      if (state.mode !== 'shuffling') return;
      if (stage?.classList.contains('gathering')) {
        stopShuffleHard(true);
        return;
      }
      if (!canRunShuffle()) {
        stopShuffleHard();
        return;
      }
      if (!state.startTime) state.startTime = now;
      const elapsedMs = Math.max(0, now - state.startTime);
      for (let i = 0; i < cards.length; i++) {
        const pose = cardShufflePose({
          index: i,
          rank: state.ranks[i],
          cardCount: cards.length,
          ringAngle: state.ringAngle,
          depth: state.depth,
          cardWidth: state.cardWidth,
          elapsedMs,
        });
        state.lastPoses[i] = pose;
        cards[i].style.transform = formatCardTransform(pose);
      }
      if (elapsedMs >= SHUFFLE_CYCLE_MS) {
        stopShuffleHard();
        scheduleShuffle(SHUFFLE_CRUISE_MS);
        return;
      }
      state.raf = requestAnimationFrame(tick);
    };
    state.raf = requestAnimationFrame(tick);
  }

  function scheduleShuffle(delayMs: number) {
    const state = shuffleStateRef.current;
    if (state.timer) {
      window.clearTimeout(state.timer);
      state.timer = 0;
    }
    if (!canRunShuffle() || state.mode !== 'idle') return;
    state.timer = window.setTimeout(() => {
      state.timer = 0;
      startShuffleCycle();
    }, delayMs);
  }

  function unwindShuffle() {
    const state = shuffleStateRef.current;
    if (state.mode === 'switching') return;
    if (state.timer) {
      window.clearTimeout(state.timer);
      state.timer = 0;
    }
    if (state.mode !== 'shuffling') return;
    if (state.raf) {
      cancelAnimationFrame(state.raf);
      state.raf = 0;
    }
    const ring = ringRef.current;
    const spin = ring?.querySelector('.spin');
    const stage = ring?.closest('.stage');
    if (!ring || !spin || !state.lastPoses.length || prefersReducedMotion()) {
      stopShuffleHard();
      return;
    }
    if (stage?.classList.contains('gathering')) {
      stopShuffleHard(true);
      return;
    }
    const cards = Array.from(spin.children) as HTMLElement[];
    const snapshot = state.lastPoses.slice();
    const depth = state.depth;
    let startTime = 0;
    state.mode = 'unwinding';

    const tick = (now: number) => {
      if (state.mode !== 'unwinding') return;
      if (stage?.classList.contains('gathering')) {
        stopShuffleHard(true);
        return;
      }
      if (!startTime) startTime = now;
      const t = Math.min(1, Math.max(0, (now - startTime) / SHUFFLE_UNWIND_MS));
      for (let i = 0; i < cards.length; i++) {
        const from = snapshot[i] ?? ringCardPose(i, cards.length, depth);
        const to = ringCardPose(i, cards.length, depth);
        cards[i].style.transform = formatCardTransform(interpolateCardPose(from, to, t));
      }
      if (t >= 1) {
        stopShuffleHard();
        if (canRunShuffle()) scheduleShuffle(SHUFFLE_CRUISE_MS);
        return;
      }
      state.raf = requestAnimationFrame(tick);
    };
    state.raf = requestAnimationFrame(tick);
  }

  function startSwitchShuffle(targetAlbum: number, switchDirection: number) {
    const snapshot = pendingSwitchRef.current;
    pendingSwitchRef.current = null;
    const ring = ringRef.current;
    if (!ring) {
      shownIndexRef.current = targetAlbum;
      setShownIndex(targetAlbum);
      switchingRef.current = false;
      setSwitching(false);
      return;
    }
    const stage = ring.closest('.stage');
    if (stage?.classList.contains('gathering')) {
      shownIndexRef.current = targetAlbum;
      setShownIndex(targetAlbum);
      switchingRef.current = false;
      setSwitching(false);
      stopShuffleHard(true);
      return;
    }
    const tilt = ring.querySelector<HTMLElement>('.tilt');
    const dial = ring.querySelector<HTMLElement>('.dial');
    const deal = ring.querySelector<HTMLElement>('.deal');
    const spin = ring.querySelector<HTMLElement>('.spin');
    if (!tilt || !dial || !deal || !spin) {
      shownIndexRef.current = targetAlbum;
      setShownIndex(targetAlbum);
      switchingRef.current = false;
      setSwitching(false);
      return;
    }
    const cards = Array.from(spin.children) as HTMLElement[];
    if (!cards.length) {
      shownIndexRef.current = targetAlbum;
      setShownIndex(targetAlbum);
      switchingRef.current = false;
      setSwitching(false);
      return;
    }

    const state = shuffleStateRef.current;
    if (state.timer) {
      window.clearTimeout(state.timer);
      state.timer = 0;
    }
    if (state.raf) {
      cancelAnimationFrame(state.raf);
      state.raf = 0;
    }

    deal.dataset.shuffling = 'true';
    const reuse = snapshot && snapshot.fromPoses.length === cards.length;
    const ringAngle = reuse ? snapshot.ringAngle : rotation(dial) + rotation(deal) + rotation(spin);
    const parsedDepth = -new DOMMatrix(getComputedStyle(tilt).transform).m43;
    const depth = reuse ? snapshot.depth : (Number.isFinite(parsedDepth) && parsedDepth > 0 ? parsedDepth : 300);
    const firstImg = ring.querySelector('img');
    const cardWidth = reuse ? snapshot.cardWidth : ((firstImg ? parseFloat(getComputedStyle(firstImg).width) : 0) || 180);
    const ranks = reuse ? snapshot.ranks : computeStackRanks(cards.length, ringAngle);
    const fromPoses = reuse ? snapshot.fromPoses : cards.map((_, i) => ringCardPose(i, cards.length, depth));

    state.mode = 'switching';
    state.startTime = 0;
    state.ringAngle = ringAngle;
    state.depth = depth;
    state.cardWidth = cardWidth;
    state.ranks = ranks;
    state.lastPoses = fromPoses.slice();
    switchingRef.current = true;
    setSwitching(true);

    let swapped = false;
    const tick = (now: number) => {
      if (state.mode !== 'switching') return;
      if (stage?.classList.contains('gathering')) {
        if (!swapped) {
          swapped = true;
          shownIndexRef.current = targetAlbum;
          setShownIndex(targetAlbum);
        }
        switchingRef.current = false;
        setSwitching(false);
        stopShuffleHard(true);
        return;
      }
      if (!state.startTime) state.startTime = now;
      const elapsedMs = Math.max(0, now - state.startTime);
      if (!swapped && elapsedMs >= SWITCH_SWAP_MS) {
        swapped = true;
        shownIndexRef.current = targetAlbum;
        setShownIndex(targetAlbum);
      }
      for (let i = 0; i < cards.length; i++) {
        const pose = cardSwitchShufflePose({
          index: i,
          rank: state.ranks[i],
          cardCount: cards.length,
          ringAngle: state.ringAngle,
          depth: state.depth,
          cardWidth: state.cardWidth,
          elapsedMs,
          direction: switchDirection,
          fromPose: fromPoses[i],
        });
        state.lastPoses[i] = pose;
        cards[i].style.transform = formatCardTransform(pose);
      }
      if (elapsedMs >= SWITCH_SHUFFLE_MS) {
        if (!swapped) {
          swapped = true;
          shownIndexRef.current = targetAlbum;
          setShownIndex(targetAlbum);
        }
        stopShuffleHard();
        switchingRef.current = false;
        setSwitching(false);
        scheduleShuffle(SHUFFLE_CRUISE_MS);
        return;
      }
      state.raf = requestAnimationFrame(tick);
    };
    state.raf = requestAnimationFrame(tick);
  }

  // 切换分类时执行叠牌洗牌换图；离开这一节或开启减少动态效果时直接同步。
  useLayoutEffect(() => {
    if (!isCurrent) {
      ringHoveredRef.current = false;
      ringFocusedRef.current = false;
      ringDraggingRef.current = false;
      pendingSwitchRef.current = null;
      stopShuffleHard();
      if (switchingRef.current) {
        switchingRef.current = false;
        setSwitching(false);
      }
      if (shownIndexRef.current !== album) {
        shownIndexRef.current = album;
        setShownIndex(album);
      }
      return;
    }
    if (album !== shownIndexRef.current || pendingSwitchRef.current) {
      if (prefersReducedMotion()) {
        pendingSwitchRef.current = null;
        stopShuffleHard();
        shownIndexRef.current = album;
        setShownIndex(album);
        if (switchingRef.current) {
          switchingRef.current = false;
          setSwitching(false);
        }
        return;
      }
      const switchDirection = album >= shownIndexRef.current ? 1 : -1;
      startSwitchShuffle(album, switchDirection);
      return () => {
        stopShuffleHard();
      };
    }
  }, [album, isCurrent, isPhone]);

  // 停在某个合集且未在切图时，定时自动循环叠牌洗牌。
  useLayoutEffect(() => {
    if (switching) return;
    if (!isCurrent || isLastAlbum || picked !== null || prefersReducedMotion()) {
      if (shuffleStateRef.current.mode !== 'switching') stopShuffleHard();
      return;
    }
    if (!shuffleStateRef.current.timer) {
      scheduleShuffle(SHUFFLE_INITIAL_DELAY_MS);
    }
    return () => {
      if (shuffleStateRef.current.mode !== 'switching') stopShuffleHard();
    };
  }, [isCurrent, isLastAlbum, picked, switching, isPhone]);

  // 点开一张图片。用键盘点开时，焦点从圆环移到点开的图片上，所以要用 flushSync 让它马上出现
  function pick(index: number, event: ReactMouseEvent) {
    if (switching || isLastAlbum) return; // 洗牌切换中或登录卡片背后的图片点不开
    if (!isCurrent) return; // 用键盘滚到了别的一节，焦点还留在圆环上。这时按回车，不在看不见的地方点开图片
    stopShuffleHard();
    window.clearTimeout(exitTimersRef.current.close);
    window.clearTimeout(exitTimersRef.current.outgoing);
    setClosingPicked(null);
    setOutgoingPicked(null);
    const byKeyboard = ringRef.current?.contains(document.activeElement);
    // 从触点朝圆环中心靠拢一小段。键盘选中的图片已经在正前方。
    const box = event.detail ? ringRef.current?.getBoundingClientRect() : null;
    const x = box ? (event.clientX - box.left - box.width / 2) * 0.16 : 0;
    const y = box ? (event.clientY - box.top - box.height / 2) * 0.16 : 0;
    flushSync(() => setPicked({ index, x, y }));
    if (byKeyboard) pickedRef.current?.focus({ preventScroll: true });
  }

  // 收起点开的图片。用键盘收起时，焦点回到圆环上的同一张
  function unpick(restoreFocus = pickedRef.current?.matches(':focus-visible')) {
    if (picked === null) return;
    window.clearTimeout(exitTimersRef.current.outgoing);
    setOutgoingPicked(null);
    if (isCurrent && !prefersReducedMotion()) {
      const key = ++ghostKeyRef.current;
      window.clearTimeout(exitTimersRef.current.close);
      setClosingPicked({ src: pictures[picked.index], x: picked.x, y: picked.y, key });
      exitTimersRef.current.close = window.setTimeout(() => {
        setClosingPicked((prev) => (prev?.key === key ? null : prev));
      }, 220);
    }
    flushSync(() => setPicked(null));
    if (restoreFocus) ringRef.current?.querySelectorAll('button')[picked.index].focus({ preventScroll: true });
  }

  // 手机上选中合集才加载。宽屏开始滚动后分批预取其余合集，末组只缺登录图。
  useEffect(() => {
    if (isPhone) return;
    const queue = Array.from(
      new Set([
        ...ALBUMS[1].pictures,
        ...ALBUMS[2].pictures,
        ...ALBUMS[3].pictures,
        ...ALBUMS[4].pictures,
        '/images/signin-flag.webp',
      ]),
    );
    let cursor = 0;
    let cancelled = false;
    let idleId: number | undefined;
    let timerId: number | undefined;
    const hasIdle = typeof window.requestIdleCallback === 'function';

    function scheduleNext() {
      if (cancelled || cursor >= queue.length) return;
      if (hasIdle) idleId = window.requestIdleCallback(work, { timeout: 250 });
      else timerId = window.setTimeout(work, 32);
    }

    function work() {
      idleId = undefined;
      timerId = undefined;
      if (cancelled) return;
      const preloaded = preloadedRef.current;
      let decoded = 0;
      while (cursor < queue.length && decoded < 2) {
        const src = queue[cursor++];
        if (preloaded.has(src)) continue;
        const image = new Image();
        image.decoding = 'async';
        image.fetchPriority = 'low';
        image.src = src;
        image.decode?.().catch(() => {});
        preloaded.set(src, image);
        decoded++;
      }
      scheduleNext();
    }

    function start() {
      if (window.scrollY <= 0) return;
      window.removeEventListener('scroll', start);
      scheduleNext();
    }
    window.addEventListener('scroll', start);
    start();
    return () => {
      window.removeEventListener('scroll', start);
      cancelled = true;
      if (idleId !== undefined && typeof window.cancelIdleCallback === 'function') {
        window.cancelIdleCallback(idleId);
      }
      if (timerId !== undefined) window.clearTimeout(timerId);
      preloadedRef.current.clear();
    };
  }, [isPhone]);

  // 停在分类时优先确保下一组照片已加载并解码，防止从当前组切到下一组时掉帧。
  useEffect(() => {
    if (!isCurrent || isPhone) return;
    const nextIndex = album + 1;
    if (nextIndex >= ALBUMS.length) return;
    const sources = nextIndex === ALBUMS.length - 1 ? ['/images/signin-flag.webp'] : ALBUMS[nextIndex].pictures;
    const preloaded = preloadedRef.current;
    for (const src of sources) {
      if (preloaded.has(src)) continue;
      const image = new Image();
      image.decoding = 'async';
      image.src = src;
      image.decode?.().catch(() => {});
      preloaded.set(src, image);
    }
  }, [isCurrent, album, isPhone]);

  // 点开了一张图片时，按 Esc，或者点这一节以外的地方，也收起来
  useEffect(() => {
    if (picked === null) return;
    const handleOutsideClick = (event: MouseEvent) => {
      if (event.target instanceof Element && !event.target.closest('.albums')) unpick();
    };
    const handleEscape = (event: KeyboardEvent) => {
      if (event.key !== 'Escape') return;
      // 刚从 #albums 进入时，浏览器可能把焦点退回页面。已经移到别的控件时则留在那里。
      unpick(document.activeElement === document.body || document.activeElement === pickedRef.current);
    };
    window.addEventListener('click', handleOutsideClick);
    window.addEventListener('keydown', handleEscape);
    return () => {
      window.removeEventListener('click', handleOutsideClick);
      window.removeEventListener('keydown', handleEscape);
    };
  }, [picked]);

  // 换到第几个合集，从 0 数起
  function showAlbum(next: number) {
    const state = shuffleStateRef.current;
    if (state.mode !== 'idle' && state.lastPoses.length > 0) {
      pendingSwitchRef.current = {
        fromPoses: state.lastPoses.slice(),
        ringAngle: state.ringAngle,
        depth: state.depth,
        cardWidth: state.cardWidth,
        ranks: state.ranks.slice(),
      };
    } else {
      pendingSwitchRef.current = null;
    }
    ringHoveredRef.current = false;
    ringFocusedRef.current = false;
    unpick();
    hoverRef.current = null;
    if (next === album) {
      pendingSwitchRef.current = null;
      return;
    }
    if (isPhone && isCurrent && next !== shownIndexRef.current) {
      for (const src of ALBUMS[next].pictures) {
        const image = new Image();
        image.src = src;
      }
    }
    setAlbum(next);
  }

  function paintTicks() {
    const container = ticksRef.current;
    if (!container) return;
    const nodes = container.children;
    const perRow = perRowRef.current;
    const state = waveRef.current;
    let lastWeights = lastTickWeightsRef.current;
    if (lastWeights.length !== nodes.length) {
      lastWeights = new Array(nodes.length).fill(-1);
      lastTickWeightsRef.current = lastWeights;
    }
    for (let i = 0; i < nodes.length; i++) {
      const weight = tickWaveWeight(tickRowPos(i, perRow), state);
      if (Math.abs(weight - lastWeights[i]) < 0.0005) continue;
      lastWeights[i] = weight;
      const node = nodes[i] as HTMLElement;
      const { scaleX, scaleY, opacity } = tickVisual(weight);
      node.style.transform = `scale(${scaleX.toFixed(4)}, ${scaleY.toFixed(4)})`;
      node.style.opacity = opacity.toFixed(4);
    }
  }

  function kickWave() {
    if (prefersReducedMotion() || !isCurrentRef.current) {
      cancelAnimationFrame(rafRef.current);
      rafRef.current = 0;
      waveRef.current = createWaveState(albumRef.current);
      paintTicks();
      return;
    }
    if (rafRef.current) return;
    lastTimeRef.current = 0;
    const tick = (now: number) => {
      const dt = lastTimeRef.current ? (now - lastTimeRef.current) / 1000 : 1 / 60;
      lastTimeRef.current = now;
      const moving = stepWave(waveRef.current, albumRef.current, hoverRef.current, dt);
      paintTicks();
      if (moving) rafRef.current = requestAnimationFrame(tick);
      else rafRef.current = 0;
    };
    rafRef.current = requestAnimationFrame(tick);
  }

  useLayoutEffect(() => {
    if (!isCurrent || prefersReducedMotion()) {
      hoverRef.current = null;
      cancelAnimationFrame(rafRef.current);
      rafRef.current = 0;
      waveRef.current = createWaveState(album);
      paintTicks();
      return;
    }
    kickWave();
  }, [album, isCurrent, isPhone]);

  useEffect(() => {
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const onMotionChange = () => {
      if (motion.matches) {
        hoverRef.current = null;
        cancelAnimationFrame(rafRef.current);
        rafRef.current = 0;
        waveRef.current = createWaveState(albumRef.current);
        paintTicks();
        stopShuffleHard();
      } else if (canRunShuffle()) {
        scheduleShuffle(SHUFFLE_INITIAL_DELAY_MS);
      }
    };
    const onPointerEnd = () => {
      if (!ringDraggingRef.current) return;
      ringDraggingRef.current = false;
      scheduleShuffle(1800);
    };
    motion.addEventListener('change', onMotionChange);
    window.addEventListener('pointerup', onPointerEnd);
    window.addEventListener('pointercancel', onPointerEnd);
    return () => {
      motion.removeEventListener('change', onMotionChange);
      window.removeEventListener('pointerup', onPointerEnd);
      window.removeEventListener('pointercancel', onPointerEnd);
      cancelAnimationFrame(rafRef.current);
      rafRef.current = 0;
      stopShuffleHard();
    };
  }, []);

  // 离开这一节，点开的图片和退场残影都立即收起来
  useEffect(() => {
    if (isCurrent) return;
    window.clearTimeout(exitTimersRef.current.login);
    window.clearTimeout(exitTimersRef.current.close);
    window.clearTimeout(exitTimersRef.current.outgoing);
    setPicked(null);
    setExitingLogin(false);
    setClosingPicked(null);
    setOutgoingPicked(null);
  }, [isCurrent]);

  useEffect(() => () => {
    window.clearTimeout(exitTimersRef.current.login);
    window.clearTimeout(exitTimersRef.current.close);
    window.clearTimeout(exitTimersRef.current.outgoing);
  }, []);

  useImperativeHandle(ref, () => ({
    canStep: direction => picked !== null || (direction > 0 ? !isLastAlbum : album > 0),
    step(direction) {
      if (picked !== null) return unpick();
      const next = album + direction;
      if (ALBUMS[next]) showAlbum(next);
    },
    reset() {
      if (album !== 0) showAlbum(0);
    },
  }));

  function movePreview(way: number) {
    if (picked === null) return;
    const nextIndex = (picked.index + way + pictures.length) % pictures.length;
    if (!prefersReducedMotion()) {
      const key = ++ghostKeyRef.current;
      window.clearTimeout(exitTimersRef.current.outgoing);
      setOutgoingPicked({ src: pictures[picked.index], x: -way * 24, key });
      exitTimersRef.current.outgoing = window.setTimeout(() => {
        setOutgoingPicked((prev) => (prev?.key === key ? null : prev));
      }, 240);
      setPicked({ index: nextIndex, x: way * 24, y: 0 });
    } else {
      setOutgoingPicked(null);
      setPicked({ index: nextIndex, x: 0, y: 0 });
    }
  }

  const moveRing = useRing(ringRef, movePreview);

  useArrowKeys(isCurrent, (way) => {
    if (picked === null) moveRing(way);
    else movePreview(way);
  });

  const showLogin = isLastAlbum && !switching;
  const ringLook = showLogin ? 'blurred' : picked !== null ? 'hidden' : undefined;
  const tickCount = isPhone ? PHONE_TICK_COUNT : DESKTOP_TICK_COUNT;

  useEffect(() => {
    const prev = wasShowingLoginRef.current;
    wasShowingLoginRef.current = showLogin;
    if (showLogin || !isCurrent) {
      window.clearTimeout(exitTimersRef.current.login);
      setExitingLogin(false);
      return;
    }
    if (prev && !showLogin && !prefersReducedMotion()) {
      window.clearTimeout(exitTimersRef.current.login);
      setExitingLogin(true);
      exitTimersRef.current.login = window.setTimeout(() => setExitingLogin(false), 260);
    }
  }, [showLogin, isCurrent]);

  return (
    <section className="albums" aria-label="分类合集">
      {picked !== null && <div className="backdrop" aria-hidden="true" onClick={() => unpick()} />}

      <div className="picker">
        <div ref={ticksRef} className="picker-ticks" aria-hidden="true">
          {Array.from({ length: tickCount }, (_, i) => (
            <span key={i} className="tick" />
          ))}
        </div>

        <div
          className="picker-names"
          role="group"
          aria-label="选择合集"
          onMouseLeave={() => {
            hoverRef.current = null;
            kickWave();
          }}
        >
          {ALBUMS.map((item, i) => (
            <button
              key={item.label}
              type="button"
              className="name"
              aria-pressed={i === album}
              style={{ '--color': ALBUM_COLORS[Math.abs(i - album)] } as CSSProperties}
              onMouseEnter={() => {
                if (!supportsFineHover()) return;
                hoverRef.current = i;
                kickWave();
              }}
              onClick={() => showAlbum(i)}
            >
              <span className="arrow">
                <svg viewBox="0 0 24 24" aria-hidden="true">
                  <path d="M2 12h18M12.5 4l8 8-8 8" />
                </svg>
              </span>
              <span>{item.label}</span>
            </button>
          ))}
        </div>
      </div>

      <div
        className="ring-box"
        onPointerDown={(event) => {
          if (event.pointerType === 'mouse') return;
          ringDraggingRef.current = true;
          unwindShuffle();
        }}
        onKeyDown={(event) => {
          // 按住回车不放只算一次，不然图片会不停地点开又收起
          if (event.repeat && event.key === 'Enter') event.preventDefault();
        }}
      >
        <div
          ref={ringRef}
          className="ring"
          data-look={ringLook}
          inert={picked !== null} // 圆环还在淡出时，焦点也不能再回到上面
          onMouseLeave={() => {
            ringHoveredRef.current = false;
            scheduleShuffle(SHUFFLE_CRUISE_MS);
          }}
          onFocus={() => {
            ringFocusedRef.current = true;
            unwindShuffle();
          }}
          onBlur={(event) => {
            if (ringRef.current?.contains(event.relatedTarget as Node | null)) return;
            ringFocusedRef.current = false;
            scheduleShuffle(SHUFFLE_CRUISE_MS);
          }}
        >
          <div className="tilt">
            <div className="dial">
              <div className="deal">
                <div className="spin">
                  {ALBUMS[shownIndex].pictures.map((src, index) => (
                    <div
                      key={index} // 换合集时只换图片，键盘选到的位置不变
                      className="card"
                      style={{
                        '--index': index,
                        '--lift': index % 2 ? -1 : 1,
                      } as CSSProperties}
                      onPointerMove={(event) => {
                        if (event.pointerType !== 'mouse' || !supportsFineHover()) return;
                        if (!ringHoveredRef.current) {
                          ringHoveredRef.current = true;
                          unwindShuffle();
                        }
                      }}
                      onMouseLeave={(event) => {
                        if (!(event.relatedTarget instanceof Element) || !event.relatedTarget.closest('.card')) {
                          ringHoveredRef.current = false;
                          scheduleShuffle(SHUFFLE_CRUISE_MS);
                        }
                      }}
                      onClick={(event) => pick(index, event)}
                    >
                      {SLICES.map((slice) => (
                        <span key={slice} className="slice" style={{ '--index': slice } as CSSProperties}>
                          <Artwork key={src} src={src} alt="" width={420} height={560} decoding="async" />
                        </span>
                      ))}
                      {/* 给键盘和读屏软件用，看不见。鼠标和手指点的是图片，点不到它 */}
                      {!isLastAlbum && <button type="button" aria-label={nameOf(index)} />}
                    </div>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </div>

        {picked !== null && (
          <div className="in-front spotlight" onClick={() => unpick()}>
            {outgoingPicked && (
              <span
                key={outgoingPicked.key}
                className="picked-photo picked-outgoing"
                aria-hidden="true"
                style={{ '--offset': `${outgoingPicked.x}px 0px` } as CSSProperties}
                onAnimationEnd={() => setOutgoingPicked((prev) => (prev?.key === outgoingPicked.key ? null : prev))}
              >
                <img src={outgoingPicked.src} alt="" />
              </span>
            )}
            <button
              ref={pickedRef}
              type="button"
              className="picked-card"
              aria-label={`${nameOf(picked.index)}，返回合集`}
            >
              {/* 只替换画面，连续按方向键时焦点留在同一个按钮上。 */}
              <span
                key={picked.index}
                className="picked-photo"
                style={{ '--offset': `${picked.x}px ${picked.y}px` } as CSSProperties}
              >
                <img src={pictures[picked.index]} alt="" />
              </span>
            </button>
          </div>
        )}

        {closingPicked && picked === null && (
          <div className="in-front spotlight spotlight-exit" aria-hidden="true">
            <span
              key={closingPicked.key}
              className="picked-photo picked-exit"
              style={{ '--offset': `${closingPicked.x}px ${closingPicked.y}px` } as CSSProperties}
              onAnimationEnd={() => setClosingPicked((prev) => (prev?.key === closingPicked.key ? null : prev))}
            >
              <img src={closingPicked.src} alt="" />
            </span>
          </div>
        )}

        {showLogin && (
          <div className="in-front">
            <div className="signin" role="region" aria-label="登录">
              <img className="signin-frog" src="/images/signin-flag.webp" alt="" width={495} height={509} />
              <div className="signin-card">
                <h2>登录，查看更多表情包</h2>
                <Link className="pill" to="/login">
                  登录
                </Link>
              </div>
            </div>
          </div>
        )}

        {exitingLogin && !showLogin && (
          <div className="in-front in-front-exit" aria-hidden="true">
            <div
              className="signin-exit"
              onAnimationEnd={(event) => {
                if (event.target === event.currentTarget) setExitingLogin(false);
              }}
            >
              <img className="signin-frog" src="/images/signin-flag.webp" alt="" width={495} height={509} />
              <div className="signin-card">
                <h2>登录，查看更多表情包</h2>
                <span className="pill">登录</span>
              </div>
            </div>
          </div>
        )}
      </div>
      {isLastAlbum ? <NextArrow to="tour" /> : (
        <button type="button" className="next" aria-label={`往下看${ALBUMS[album + 1].label}`}
          onClick={() => showAlbum(album + 1)}>
          <Icon name="double-chevron-down" />
        </button>
      )}
    </section>
  );
}
