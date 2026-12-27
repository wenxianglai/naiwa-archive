import type { ComponentPropsWithRef, KeyboardEvent, MouseEvent } from 'react';
import { useState } from 'react';
import { attempt } from '../messages';

interface PressButtonProps extends Omit<ComponentPropsWithRef<'button'>, 'onClick' | 'onKeyDown'> {
  readonly onPress: () => unknown;
}

/**
 * 会改图库的按钮都用它。做完以前再按没有用，失败时告诉用户原因。
 * 双击的第二下和按住回车不放都不算，不然会决定刚换上来、还没看过的下一张图片。
 */
export function PressButton({ onPress, ...props }: PressButtonProps) {
  const [isBusy, setIsBusy] = useState(false);

  async function handleClick(event: MouseEvent) {
    if (isBusy || event.detail > 1) return;
    setIsBusy(true); // 不用 disabled，因为它会让键盘的焦点跑掉
    await attempt(onPress);
    setIsBusy(false);
  }
  function handleKeyDown(event: KeyboardEvent) {
    if (event.repeat) event.preventDefault();
  }

  return <button type="button" {...props} aria-busy={isBusy} onClick={handleClick} onKeyDown={handleKeyDown} />;
}
