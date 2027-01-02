import { useLayoutEffect, useRef, useState } from 'react';
import type { CSSProperties, KeyboardEvent, PointerEvent, RefObject } from 'react';
import { rememberQueuePosition } from './queuePosition';

const MIN_QUEUE_WIDTH = 208;
const MIN_PREVIEW_WIDTH = 320;
const DIVIDER_WIDTH = 24;
const RESIZE_STEP = 24;

const reviewWidth = (width: number) => width <= 1116 ? 232 : 272;

// 只记录已解码且可见的缩略图。换列时限制位移，避免图片横穿整个队列。
function captureTiles(queue: HTMLElement) {
  const bounds = queue.getBoundingClientRect();
  const gap = parseFloat(getComputedStyle(queue).columnGap) || 0;
  const visible = new Map<HTMLElement, DOMRect>();
  for (const image of queue.querySelectorAll('img[data-state="ready"]')) {
    const tile = image.parentElement;
    if (!tile || tile.parentElement !== queue) continue;
    const rect = tile.getBoundingClientRect();
    if (rect.bottom > bounds.top && rect.top < bounds.bottom) visible.set(tile, rect);
  }
  return () => {
    const area = queue.getBoundingClientRect();
    const moves = [];
    for (const [tile, from] of visible) {
      const to = tile.getBoundingClientRect();
      if (!to.width || to.bottom <= area.top || to.top >= area.bottom) continue;
      const dx = from.x - to.x + (from.width - to.width) / 2;
      const dy = from.y - to.y + (from.height - to.height) / 2;
      // 每侧最多借用一半间距，缩小时留出的空间也能用于平移。
      const scale = Math.min(1, Math.max(.92, from.width / to.width));
      const limit = (gap * .8 + to.width * (1 - scale)) / 2;
      const fraction = Math.min(1, limit / Math.max(1, Math.abs(dx), Math.abs(dy)));
      moves.push({ tile, transform: `translate(${dx * fraction}px, ${dy * fraction}px) scale(${scale})` });
    }
    for (const { tile, transform } of moves) {
      tile.animate([{ transform }, { transform: 'none' }], {
        duration: 170, easing: 'cubic-bezier(.2,.8,.2,1)',
      });
    }
  };
}

export function useQueueResize(
  queueRef: RefObject<HTMLDivElement | null>,
  queueId: string,
  label: string,
  resetKey?: string,
  defaultWidth: (width: number) => number = reviewWidth,
) {
  const deskRef = useRef<HTMLDivElement>(null);
  const drag = useRef<{
    x: number; width: number; next: number; handle: HTMLDivElement;
    displayed: number; frame: number | null; lastTime: number;
    pointerId: number; reduceMotion: boolean;
    restore: () => void; animate?: () => void;
  } | null>(null);
  const [deskWidth, setDeskWidth] = useState(0);
  const [preferredQueueWidth, setPreferredQueueWidth] = useState<number>();
  const maxQueueWidth = Math.max(MIN_QUEUE_WIDTH, Math.min(
    Math.floor(deskWidth * 0.6), deskWidth - MIN_PREVIEW_WIDTH - DIVIDER_WIDTH,
  ));
  const defaultQueueWidth = defaultWidth(deskWidth);
  const queueWidth = Math.min(preferredQueueWidth ?? defaultQueueWidth, maxQueueWidth);

  useLayoutEffect(() => {
    const deskElement = deskRef.current;
    if (!deskElement) return;
    const measure = () => setDeskWidth(deskElement.clientWidth);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(deskElement);
    return () => observer.disconnect();
  }, []);

  useLayoutEffect(() => () => {
    if (!drag.current) return;
    if (drag.current.frame !== null) cancelAnimationFrame(drag.current.frame);
    drag.current.handle.style.removeProperty('translate');
    delete drag.current.handle.dataset.resizing;
    drag.current = null;
  }, [resetKey]);

  function clampWidth(width: number) {
    return Math.min(maxQueueWidth, Math.max(MIN_QUEUE_WIDTH, width));
  }

  function startResize(event: PointerEvent<HTMLDivElement>) {
    if (event.button !== 0 || !event.isPrimary || drag.current || !queueRef.current) return;
    event.preventDefault();
    const restore = rememberQueuePosition(queueRef.current);
    const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    const animate = reduceMotion ? undefined : captureTiles(queueRef.current);
    event.currentTarget.focus({ preventScroll: true });
    event.currentTarget.setPointerCapture(event.pointerId);
    event.currentTarget.dataset.resizing = 'true';
    drag.current = {
      x: event.clientX, width: queueWidth, next: queueWidth, handle: event.currentTarget,
      displayed: queueWidth, frame: null, lastTime: 0,
      pointerId: event.pointerId, reduceMotion, restore, animate,
    };
  }

  // 每帧只移动把手。短距离平滑跟随，快速拖动时最多落后 6px。
  function drawDivider(time: number) {
    const active = drag.current;
    if (!active) return;
    const elapsed = active.lastTime ? time - active.lastTime : 16;
    const gap = active.next - active.displayed;
    const remaining = Math.min(6, Math.abs(gap) * Math.exp(-elapsed / 14));
    active.displayed = remaining < 0.25 ? active.next : active.next - Math.sign(gap) * remaining;
    active.handle.style.translate = `${active.displayed - active.width}px`;
    active.lastTime = time;
    active.frame = active.displayed === active.next ? null : requestAnimationFrame(drawDivider);
  }

  function moveDivider(event: PointerEvent<HTMLDivElement>) {
    const active = drag.current;
    if (!active || !event.currentTarget.hasPointerCapture(event.pointerId)) return;
    const next = clampWidth(active.width + event.clientX - active.x);
    if (next === active.next) return;
    active.next = next;
    if (active.reduceMotion) {
      active.handle.style.translate = `${next - active.width}px`;
    } else {
      active.frame ??= requestAnimationFrame(drawDivider);
    }
  }

  function finishResize(event: PointerEvent<HTMLDivElement>) {
    const active = drag.current;
    if (!active || event.pointerId !== active.pointerId) return;
    drag.current = null;
    if (active.frame !== null) cancelAnimationFrame(active.frame);
    active.handle.style.removeProperty('translate');
    delete active.handle.dataset.resizing;
    if (event.type === 'pointercancel' || !deskRef.current) return;
    // 松手时按指针的实际位置重排，避免丢掉最后一帧的位移。
    const next = clampWidth(event.type === 'pointerup' ? active.width + event.clientX - active.x : active.next);
    if (next === queueWidth) return;
    deskRef.current.style.setProperty('--review-queue-width', `${next}px`);
    active.restore();
    active.animate?.();
    setPreferredQueueWidth(next);
  }

  function resizeWithKeyboard(event: KeyboardEvent<HTMLDivElement>) {
    if (drag.current || !queueRef.current || !deskRef.current) return;
    let next: number;
    switch (event.key) {
      case 'ArrowLeft': next = clampWidth(queueWidth - RESIZE_STEP); break;
      case 'ArrowRight': next = clampWidth(queueWidth + RESIZE_STEP); break;
      case 'Home': next = MIN_QUEUE_WIDTH; break;
      case 'End': next = maxQueueWidth; break;
      default: return;
    }
    event.preventDefault();
    const restore = rememberQueuePosition(queueRef.current);
    deskRef.current.style.setProperty('--review-queue-width', `${next}px`);
    restore();
    setPreferredQueueWidth(next);
  }

  return {
    deskRef,
    style: {
      '--review-queue-width': `${queueWidth}px`,
      '--review-divider-width': `${DIVIDER_WIDTH}px`,
    } as CSSProperties,
    divider: (
      <div
        className="review-divider"
        role="separator"
        tabIndex={0}
        aria-orientation="vertical"
        aria-label={label}
        aria-controls={queueId}
        aria-valuemin={MIN_QUEUE_WIDTH}
        aria-valuemax={maxQueueWidth}
        aria-valuenow={queueWidth}
        aria-valuetext={`${queueWidth} 像素`}
        onPointerDown={startResize}
        onPointerMove={moveDivider}
        onPointerUp={finishResize}
        onPointerCancel={finishResize}
        onLostPointerCapture={finishResize}
        onKeyDown={resizeWithKeyboard}
      />
    ),
  };
}
