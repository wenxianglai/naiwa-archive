import { useLayoutEffect, useRef, useState, type ComponentPropsWithoutRef, type ReactElement } from 'react';

interface OptionListProps extends ComponentPropsWithoutRef<'ul'> {
  active: number | null;
  children: ReactElement[] | false;
}

/** 关闭时只保留退场画面，焦点和点击立即交还给页面。 */
export function OptionList({ active, children, ...props }: OptionListProps) {
  const ref = useRef<HTMLUListElement>(null);
  const [last, setLast] = useState(children);
  const open = !!children;
  if (children && children !== last) setLast(children);

  useLayoutEffect(() => {
    const list = ref.current;
    if (!list) return;
    if (open) {
      list.scrollTop = 0;
      return;
    }
    const motions = list.getAnimations();
    if (!motions.length) return setLast(false);
    let closing = true;
    void Promise.allSettled(motions.map((motion) => motion.finished)).then(() => {
      if (closing) setLast(false);
    });
    return () => {
      closing = false;
    };
  }, [open]);

  // 只滚动选项，不把下面的页面或弹窗带走。
  useLayoutEffect(() => {
    const list = ref.current;
    if (!open || !list) return;
    const option = active === null ? null : list.children[active];
    if (!(option instanceof HTMLElement)) return;
    const top = option.offsetTop;
    const bottom = top + option.offsetHeight;
    if (top < list.scrollTop) list.scrollTop = top;
    else if (bottom > list.scrollTop + list.clientHeight) list.scrollTop = bottom - list.clientHeight;
  }, [open, active]);

  if (!last) return null;
  return (
    <ul
      {...props}
      ref={ref}
      role="listbox"
      inert={!open}
      aria-hidden={!open}
      onMouseDown={(event) => event.preventDefault()}
      onClickCapture={(event) => {
        if (!open) event.stopPropagation();
      }}
    >
      {last}
    </ul>
  );
}
