import { useCallback, useRef } from 'react';
import { useNavigationType } from 'react-router-dom';

/** 通过链接进入和换组时让前几项依次出现。搜索框里的字和轮询结果不参与分组。 */
export function useCollectionMotion(selector: string, group?: string | null) {
  const restoring = useRef(useNavigationType() === 'PUSH' ? null : { selector, group });
  const active = useRef<{
    root: HTMLElement;
    selector: string;
    group?: string | null;
    attached: boolean;
    detach: () => void;
  } | null>(null);
  return useCallback((root: HTMLElement | null) => {
    if (!root) return;
    if (restoring.current?.selector === selector && restoring.current.group === group) return;
    restoring.current = null;

    // 严格模式会在同一次提交里解绑再绑定同一节点，沿用已经排队或播放中的动画。
    const previous = active.current;
    if (previous?.root === root && previous.selector === selector && previous.group === group) {
      previous.attached = true;
      return previous.detach;
    }
    const run = { root, selector, group, attached: true, detach };
    active.current = run;
    function detach() {
      run.attached = false;
      queueMicrotask(() => {
        if (run.attached) return;
        if (active.current === run) active.current = null;
        stop();
      });
    }
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');

    const animations: Animation[] = [];
    function stop() {
      motion.removeEventListener('change', stop);
      for (const animation of animations) animation.cancel();
      animations.length = 0;
    }

    // 审核台先切标签再更新队列，等本次操作里的同步更新和滚动定位都结束。
    queueMicrotask(() => {
      if (!run.attached || motion.matches) return;
      const candidates = root.querySelectorAll(selector);
      const items: Element[] = [];
      for (let i = 0; i < Math.min(candidates.length, 8); i++) {
        const item = candidates[i];
        const rect = item.getBoundingClientRect();
        if (rect.bottom > 0 && rect.top < innerHeight && rect.right > 0 && rect.left < innerWidth) items.push(item);
      }
      if (!items.length) return;
      for (const [index, item] of items.entries()) {
        // 只移动缩略图，表格和点击范围保持原位。按压仍可独立改变 scale。
        const from = item.matches('img, .avatar')
          ? { opacity: .55, transform: 'translateY(4px) scale(.98)' }
          : { opacity: .65 };
        animations.push(item.animate([from, {}], {
          duration: 260,
          delay: Math.min(index, 3) * 20,
          fill: 'backwards',
          easing: 'cubic-bezier(.2, .8, .25, 1)',
        }));
      }
      motion.addEventListener('change', stop);
      animations.at(-1)!.onfinish = stop;
    });
    return detach;
  }, [selector, group]);
}
