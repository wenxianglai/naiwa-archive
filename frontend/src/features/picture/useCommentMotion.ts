import { useLayoutEffect, useRef } from 'react';
import type { PictureComment } from '../../data/comments';

/** 评论和每组回复各自看顺序。点赞、举报和切换回复框不会重播。 */
export function useCommentMotion(rows: readonly PictureComment[]) {
  const list = useRef<HTMLDivElement>(null);
  const previous = useRef(rows);
  const stop = useRef<() => void>(undefined);

  useLayoutEffect(() => () => stop.current?.(), []);
  useLayoutEffect(() => {
    const before = previous.current;
    previous.current = rows;
    // 快速来回切换排序时，内容马上更新，沿用还没结束的过渡。
    if (rows.length === before.length && (stop.current || rows.every(({ id }, i) => id === before[i].id))) return;

    stop.current?.();
    if (!list.current || rows.length < before.length) return;
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    if (motion.matches) return;

    // 写评论会把旧的挤到下面，只让新的一条出现。换排序时只看位置变了的评论。
    const existing = rows.length > before.length ? new Set(before.map(({ id }) => id)) : null;
    const visible: Element[] = [];
    for (const [i, { id }] of rows.entries()) {
      if (existing ? existing.has(id) : before[i].id === id) continue;
      const node = list.current.children[i];
      const rect = node.getBoundingClientRect();
      if (rect.top >= window.innerHeight) break;
      if (rect.bottom > 0) visible.push(node);
    }
    if (!visible.length) return;

    // 切换排序时同时更新，展开多条回复才错开。评论长短不一，不缩放文字。
    const animations = visible.map((node, index) => node.animate(
      [{ opacity: .62, translate: existing ? '0 5px' : '0 0' }, { opacity: 1, translate: '0 0' }],
      {
        duration: 240,
        delay: existing ? Math.min(index, 3) * 18 : 0,
        easing: 'cubic-bezier(.2, 0, 0, 1)',
        fill: 'backwards',
      },
    ));
    const last = animations.at(-1)!;
    function cancel() {
      last.onfinish = null;
      motion.removeEventListener('change', cancel);
      animations.forEach((animation) => animation.cancel());
      stop.current = undefined;
    }
    motion.addEventListener('change', cancel);
    last.onfinish = cancel;
    stop.current = cancel;
  });

  return list;
}
