import { useLayoutEffect, useRef, type ReactNode } from 'react';
import { useNavigationType } from 'react-router-dom';
import type { PictureItem } from '../data/pictures';

interface SearchResultsProps {
  /** 当前显示的查询。还在等待结果时传 null */
  readonly query: string | null;
  readonly pictures: readonly PictureItem[];
  readonly total?: number;
  readonly children: ReactNode;
}

export function SearchResults({ query, pictures, total = pictures.length, children }: SearchResultsProps) {
  const group = useRef<HTMLDivElement>(null);
  const previous = useRef<{ query: string; pictures: readonly PictureItem[]; total: number } | null>(null);
  const motion = useRef<Animation | null>(null);
  const navigation = useNavigationType();

  useLayoutEffect(() => {
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    const stop = () => motion.current?.cancel();
    reduced.addEventListener('change', stop);
    return () => {
      reduced.removeEventListener('change', stop);
      stop();
    };
  }, []);

  useLayoutEffect(() => {
    if (query === null) return;
    const last = previous.current;
    previous.current = { query, pictures, total };
    if (!last || navigation !== 'REPLACE' || query === last.query) return;
    if (total === last.total && pictures.length === last.pictures.length &&
        pictures.every(({ id }, index) => id === last.pictures[index].id)) return;

    // 连续输入时直接换内容，沿用还没结束的过渡，避免每个字都把图片压暗一次。
    const node = group.current;
    if (!node || node.closest('[data-arriving="true"]') || motion.current?.playState === 'running') return;
    if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    motion.current = node.animate([
      { opacity: .72, transform: 'translateY(5px)' },
      { opacity: 1, transform: 'translateY(0)' },
    ], { duration: 240, easing: 'cubic-bezier(.2, 0, 0, 1)' });
  }, [query, pictures, total, navigation]);

  return <div className="search-results" ref={group}>{children}</div>;
}
