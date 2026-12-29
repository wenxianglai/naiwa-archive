// 屏幕下方的提示，内容见 messages.ts。
import { useLayoutEffect, useRef, useState, type MouseEvent } from 'react';
import { createPortal } from 'react-dom';
import type { MessageButton } from '../messages';
import { message, pressMessageButton } from '../messages';
import { Icon } from '../../components/Icon';
import { Progress } from './Progress';

export function Message() {
  const active = message.use();
  const [last, setLast] = useState(active);
  const ref = useRef<HTMLDivElement>(null);
  const previousFocus = useRef<HTMLElement | null>(null);

  // 队列立即继续，只有画面等退场结束。新提示随时可以接替它。
  useLayoutEffect(() => {
    if (active === last) return;
    if (last && active?.key !== last.key) {
      // 换提示或设为 inert 时，浏览器可能已经把焦点移到了 body。
      if (document.activeElement === document.body || ref.current?.contains(document.activeElement)) {
        previousFocus.current?.focus({ preventScroll: true });
      }
      previousFocus.current = null;
    }
    if (active) {
      if (last?.key === active.key && last.dialog !== active.dialog) {
        // 弹窗关闭后，同一条提示换到页面上，不再入场。
        for (const motion of ref.current!.getAnimations()) motion.finish();
      }
      setLast(active);
      return;
    }
    const motions = ref.current!.getAnimations();
    if (!motions.length) return setLast(null);
    void Promise.allSettled(motions.map((motion) => motion.finished)).then(() => {
      setLast((current) => (current === last ? null : current));
    });
  }, [active, last]);

  const shown = active ?? last;
  if (!shown) return null;

  function handleClick(event: MouseEvent, button: MessageButton) {
    // 双击“下架”时，第二下可能正好落在刚出来的“撤销”上
    if (event.detail >= 2 || !active || message.get() !== active) return;
    if (event.currentTarget === document.activeElement) previousFocus.current?.focus({ preventScroll: true });
    pressMessageButton(button);
  }

  const element = (
    <div
      className="message"
      key={shown.key}
      ref={ref}
      data-problem={shown.isProblem}
      inert={!active}
      role={active ? (active.isProblem ? 'alert' : 'status') : undefined}
      onFocus={({ currentTarget, relatedTarget }) => {
        if (!currentTarget.contains(relatedTarget)) {
          previousFocus.current = relatedTarget instanceof HTMLElement ? relatedTarget : null;
        }
      }}
      onBlur={({ currentTarget, relatedTarget }) => {
        if (!currentTarget.contains(relatedTarget) && message.get()?.key === shown.key) previousFocus.current = null;
      }}
    >
      <span className="message-text">{shown.text}</span>
      {shown.progress && <Progress label="批量处理进度" {...shown.progress} />}
      {shown.buttons.map((button) =>
        button.label === '知道了' ? (
          <button
            className="message-close"
            type="button"
            key={button.label}
            aria-label="知道了"
            onClick={(event) => handleClick(event, button)}
          >
            <Icon name="close" />
          </button>
        ) : (
          <button className="text-button" type="button" key={button.label} onClick={(event) => handleClick(event, button)}>
            {button.label}
          </button>
        ),
      )}
    </div>
  );
  return shown.dialog ? createPortal(element, shown.dialog) : element;
}
