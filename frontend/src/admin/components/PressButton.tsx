import type { ComponentPropsWithRef, KeyboardEvent, MouseEvent } from 'react';
import { useRef, useState } from 'react';
import { attempt, tell } from '../messages';

type Check = () => boolean;

interface PressButtonProps extends Omit<ComponentPropsWithRef<'button'>, 'onClick' | 'onKeyDown'> {
  readonly onPress: () => unknown;
  /** 按下时留住这一帧的核对方法，松开时再用它核对原来的操作对象。 */
  readonly canPress?: Check;
}

/**
 * 会改图库的按钮都用它。做完以前再按没有用，失败时告诉用户原因。
 * 双击的第二下和按住回车不放都不算，不然会决定刚换上来、还没看过的下一张图片。
 */
export function PressButton({ onPress, canPress, ...props }: PressButtonProps) {
  const [isBusy, setIsBusy] = useState(false);
  const pointer = useRef<Check | null>(null);
  const keyboard = useRef<{ key: string; check: Check } | null>(null);
  const capture = () => !isBusy && canPress?.() ? canPress : () => false;

  async function handleClick(event: MouseEvent) {
    // 无障碍工具能直接激活按钮，不一定有前置按键。鼠标、笔和触摸都要有对应的按下。
    const fromPointer = event.detail > 0 || !!(event.nativeEvent as PointerEvent).pointerType;
    const check = fromPointer ? pointer.current : keyboard.current?.check ?? canPress;
    if (fromPointer) pointer.current = null;
    else keyboard.current = null;
    if (isBusy || event.detail > 1) return;
    if (canPress && (!check?.() || (check !== canPress && !canPress()))) {
      tell('图片或标注已变化，本次操作已取消，请重新确认。', { isProblem: true });
      return;
    }
    setIsBusy(true); // 不用 disabled，因为它会让键盘的焦点跑掉
    await attempt(onPress);
    setIsBusy(false);
  }
  function handleKeyDown(event: KeyboardEvent) {
    if (event.repeat) return event.preventDefault();
    if (!canPress || (event.key !== ' ' && event.key !== 'Enter')) return;
    if (keyboard.current) return event.preventDefault();
    keyboard.current = { key: event.key, check: capture() };
  }

  return <button type="button" {...props} aria-busy={isBusy} onClick={handleClick} onKeyDown={handleKeyDown}
    onPointerDown={(event) => {
      if (canPress && event.isPrimary && event.button === 0) pointer.current = capture();
      props.onPointerDown?.(event);
    }}
    onPointerCancel={(event) => {
      pointer.current = null;
      props.onPointerCancel?.(event);
    }}
    onKeyUp={(event) => {
      const held = keyboard.current;
      // 焦点可能已从弹窗或另一个按钮移过来，不能把之前按下的空格交给新按钮。
      if (canPress && event.key === ' ' && held?.key !== ' ') event.preventDefault();
      if (held?.key === event.key) {
        // 空格松开后才触发原生 click。若这次激活被取消，也不能锁住下一次按键。
        window.setTimeout(() => { if (keyboard.current === held) keyboard.current = null; }, 0);
      }
      props.onKeyUp?.(event);
    }}
    onBlur={(event) => {
      keyboard.current = null;
      props.onBlur?.(event);
    }}
  />;
}
