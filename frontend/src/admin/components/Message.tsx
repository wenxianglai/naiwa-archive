// 屏幕下方的提示，内容见 messages.ts。
import type { MouseEvent } from 'react';
import { createPortal } from 'react-dom';
import type { MessageButton } from '../messages';
import { message, pressMessageButton } from '../messages';

export function Message() {
  const now = message.use();
  if (!now) return null;

  function handleClick(event: MouseEvent, button: MessageButton) {
    // 双击“下架”时，第二下可能正好落在刚出来的“撤销”上
    if (event.detail < 2) pressMessageButton(button);
  }

  const element = (
    <div className="message" key={now.key} data-problem={now.isProblem} role={now.isProblem ? 'alert' : 'status'}>
      <span>{now.text}</span>
      {now.failures.length > 1 && (
        <details className="message-failures">
          <summary>查看失败清单</summary>
          <ol aria-label="失败文件和原因" tabIndex={0}>
            {now.failures.map(({ name, reason }, index) => (
              <li key={index}><bdi>{name}</bdi>（{reason}）</li>
            ))}
          </ol>
        </details>
      )}
      {now.buttons.map((button) => (
        <button className="text-button" type="button" key={button.label} onClick={(event) => handleClick(event, button)}>
          {button.label}
        </button>
      ))}
    </div>
  );
  return now.dialog ? createPortal(element, now.dialog) : element;
}
