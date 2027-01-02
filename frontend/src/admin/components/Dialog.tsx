import type { ComponentPropsWithoutRef, MouseEvent, PointerEvent, ReactNode, RefObject } from 'react';
import { useLayoutEffect, useRef } from 'react';
import { Icon } from '../../components/Icon';
import { NavIcon, type NavIconName } from './NavIcon';
import { leaveDialog } from '../messages';

interface DialogProps extends Omit<ComponentPropsWithoutRef<'dialog'>, 'onClose' | 'onClick'> {
  /** 要自己关上弹窗时，用 ref.current.close()，浏览器会把焦点还给打开它的按钮 */
  readonly ref: RefObject<HTMLDialogElement | null>;
  /** 关上以后，把这个组件拿掉 */
  readonly onClosed: () => void;
}

/** 一出现就打开的弹窗。按 Esc、按弹窗旁边或按带 data-close 的按钮时关上 */
export function Dialog({ ref, onClosed, ...props }: DialogProps) {
  const isUsedRef = useRef(false);
  const isPressedBesideRef = useRef(false);

  useLayoutEffect(() => {
    const dialog = ref.current!;
    if (!dialog.open) dialog.showModal();
    return () => leaveDialog(dialog);
  }, [ref]);

  // 双击打开弹窗时，第二下会落在弹窗里，不能让它按到什么。在弹窗里按过第一下以后，双击才算数
  function handleClickFirst(event: MouseEvent) {
    if (event.detail < 2) isUsedRef.current = true;
    if (isUsedRef.current) return;
    event.preventDefault();
    event.stopPropagation();
  }
  // 在输入框里选文字，松手时常常已经在弹窗外面。从旁边按下去的才算
  function handlePointerDown(event: PointerEvent) {
    isPressedBesideRef.current = event.target === ref.current;
  }
  function handleClick(event: MouseEvent) {
    if ((event.target as Element).closest('dialog') !== ref.current) return;
    const isBeside = event.target === ref.current && isPressedBesideRef.current;
    if (isBeside || (event.target as Element).closest('[data-close]')) ref.current?.close();
  }

  return (
    <dialog
      {...props}
      ref={ref}
      onClickCapture={handleClickFirst}
      onPointerDown={handlePointerDown}
      onClick={handleClick}
      onClose={(event) => {
        if (event.target === event.currentTarget) onClosed();
      }}
    />
  );
}

export function DialogHeader({ icon, id, children }: { icon: NavIconName; id?: string; children: ReactNode }) {
  return (
    <div className="dialog-head">
      <NavIcon name={icon} />
      <h2 id={id}>{children}</h2>
      <CloseButton />
    </div>
  );
}

export function DialogOption({ icon, label, description }: {
  icon: NavIconName; label: string; description: string;
}) {
  return (
    <>
      <span className="dialog-option-icon"><NavIcon name={icon} /></span>
      <span className="dialog-option-copy">
        <span className="dialog-option-label">{label}</span>
        <span className="dialog-option-description">{description}</span>
      </span>
    </>
  );
}

export function CloseButton() {
  return (
    <button className="icon-button" type="button" aria-label="关闭" data-close>
      <Icon name="close" />
    </button>
  );
}
