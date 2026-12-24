import type { RefObject } from 'react';
import { useEffect, useRef } from 'react';

// 左右键：这一节在屏幕中间时，按 ← 就调用 onMove(-1)，按 → 就调用 onMove(1)
export function useArrowKeys(sectionRef: RefObject<HTMLElement | null>, onMove: (way: number) => void): void {
  const onMoveRef = useRef(onMove);
  onMoveRef.current = onMove;

  useEffect(() => {
    function onKeyDown(event: KeyboardEvent) {
      const isLeft = event.key === 'ArrowLeft';
      if (!isLeft && event.key !== 'ArrowRight') return;
      if (event.repeat || event.shiftKey || event.ctrlKey || event.altKey || event.metaKey) return;

      const { top, bottom } = sectionRef.current!.getBoundingClientRect();
      const middle = window.innerHeight / 2;
      if (top > middle || bottom < middle) return;
      event.preventDefault(); // 手机上，导览的步骤名称排成一行，不要让它自己滚动
      onMoveRef.current(isLeft ? -1 : 1);
    }

    window.addEventListener('keydown', onKeyDown);
    return () => window.removeEventListener('keydown', onKeyDown);
  }, [sectionRef]);
}
