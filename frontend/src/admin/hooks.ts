// 几个页面都用到的键盘、拖放和选单。
import type { KeyboardEvent as ReactKeyboardEvent, MouseEvent as ReactMouseEvent, RefObject } from 'react';
import { useEffect, useEffectEvent, useId, useLayoutEffect, useState } from 'react';
import type { FileSelection } from './data/files';
import { onDrop } from './data/files';
import { isEnter } from './labels';

export function useTitle(title: string): void {
  useEffect(() => {
    document.title = `${title} · 奶蛙档案馆后台`;
  }, [title]);
}

/** 在整个网页上按键时做 action */
export function useKeys(action: (event: KeyboardEvent) => void): void {
  const handleKey = useEffectEvent(action);
  useEffect(() => {
    const listener = (event: KeyboardEvent) => handleKey(event);
    document.addEventListener('keydown', listener);
    return () => document.removeEventListener('keydown', listener);
  }, []);
}

/** 按 ← 时做 move(-1)，按 → 时做 move(1)。输入框里有字的时候不算，因为那时是在移动光标 */
export function useArrowKeys(move: (step: 1 | -1) => void): void {
  useKeys((event) => {
    const step = event.key === 'ArrowLeft' ? -1 : event.key === 'ArrowRight' ? 1 : undefined;
    const isShortcut = event.altKey || event.ctrlKey || event.metaKey; // Alt 加 ← 是浏览器的后退
    const target = event.target as HTMLElement;
    if (!step || isShortcut || target.closest('select') || (target as HTMLInputElement).value) return;
    event.preventDefault(); // 不要同时左右滚动
    move(step);
  });
}

/** 在 area 上松开拖来的文件时做 action。没有给 area 时，在整个网页上都可以 */
export function useDrop(action: (selection: FileSelection) => unknown, area?: RefObject<HTMLElement | null>): void {
  const handleDrop = useEffectEvent(action);
  useEffect(() => onDrop(area?.current ?? document.documentElement, (selection) => handleDrop(selection)), [area]);
}

/**
 * 弹出来的选单。可以用鼠标选，也可以用 ↑ ↓ 走、按回车选，按 Esc 收起。chosen 是选着的第几个，从它开始走。
 * 返回的 trigger 给打开它的输入框或按钮，list 给 <ul>，optionAt(第几个) 给每个 <li>。
 */
export function useMenu<Option>(options: readonly Option[], onPick: (option: Option) => void, chosen?: number) {
  const id = useId();
  const [isWanted, setIsWanted] = useState(false);
  const [current, setCurrent] = useState<number | null>(null); // 用 ↑ ↓ 走到了第几个
  const isOpen = isWanted && options.length > 0;

  useLayoutEffect(() => {
    if (current !== null) document.getElementById(`${id}-${current}`)?.scrollIntoView({ block: 'nearest' });
  }, [id, current]);

  function setOpen(next: boolean) {
    setIsWanted(next);
    setCurrent(null);
  }
  function pick(option: Option) {
    setOpen(false);
    onPick(option);
  }
  function handleKeyDown(event: ReactKeyboardEvent) {
    const isPick = isEnter(event) || (event.key === ' ' && event.currentTarget.tagName === 'BUTTON');
    const step = event.key === 'ArrowDown' ? 1 : event.key === 'ArrowUp' ? -1 : undefined;
    if (step && !isOpen) setOpen(true);
    else if (step) setCurrent(((current ?? chosen ?? (step === 1 ? -1 : 0)) + step + options.length) % options.length);
    else if (isOpen && current !== null && isPick) pick(options[current]);
    else if (isOpen && event.key === 'Escape') setOpen(false);
    else return;
    event.preventDefault(); // Esc 只收起选单，不关上弹窗
  }

  return {
    isOpen,
    setOpen,
    handleKeyDown,
    trigger: {
      'aria-expanded': isOpen,
      'aria-controls': isOpen ? id : undefined,
      'aria-activedescendant': isOpen && current !== null ? `${id}-${current}` : undefined,
    },
    list: {
      id,
      role: 'listbox',
      onMouseDown: (event: ReactMouseEvent) => event.preventDefault(), // 焦点留在输入框或按钮上
    },
    optionAt: (index: number) => ({
      id: `${id}-${index}`,
      role: 'option',
      'data-current': index === current,
      onClick: () => pick(options[index]),
    }),
  };
}
