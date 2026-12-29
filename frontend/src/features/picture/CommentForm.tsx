// 写评论和回复都用这个输入框。按回车发送，按 Shift 和回车换行
import type { KeyboardEvent, MouseEvent } from 'react';
import { useId, useRef, useState } from 'react';
import { useAccount } from '../../data/account';
import { explain } from '../../data/api';
import { isDemo } from '../../data/samples';
import { createStore } from '../../data/store';

/** 写到一半的评论，按账号和写给谁来记。离开这一页，或者重新登录以后，回来接着写。刷新以后就没有了 */
const drafts = createStore<ReadonlyMap<string, string>>(new Map());

interface CommentFormProps {
  /** 写给谁：图片的 ID，或者要回复的那条评论的 ID */
  readonly about: number | string;
  /** 读屏软件念的名字 */
  readonly label: string;
  readonly placeholder: string;
  readonly onSend: (text: string) => void | Promise<void>;
  /** 只有回复框可以取消。它一出现就能开始写 */
  readonly onCancel?: () => void;
}

export function CommentForm({ about, label, placeholder, onSend, onCancel }: CommentFormProps) {
  const draftKey = `${useAccount()?.id} ${typeof about}:${about}`;
  const [sending, setSending] = useState(false);
  const [problem, setProblem] = useState('');
  const notice = useId();
  const text = drafts.use().get(draftKey) ?? '';
  const fieldRef = useRef<HTMLTextAreaElement | null>(null);
  const isEmpty = text.trim() === '';

  const write = (next: string) => drafts.set(new Map(drafts.get()).set(draftKey, next));

  async function send() {
    if (isEmpty || sending) return;
    setSending(true);
    setProblem('');
    try {
      await onSend(text.trim());
      write('');
      if (window.matchMedia('(pointer: coarse)').matches) fieldRef.current?.blur();
    } catch (error) {
      setProblem(explain(error));
    } finally {
      setSending(false);
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    if (event.nativeEvent.isComposing || event.keyCode === 229) return; // 正在用拼音选字
    if (event.key === 'Enter' && !event.shiftKey) {
      event.preventDefault();
      send();
    }
    if (event.key === 'Escape') {
      if (onCancel && !sending) onCancel();
      else event.currentTarget.blur();
    }
  }

  // 按下按钮时，焦点留在输入框里。不然手机键盘会先收起来，按钮就从手指下面跑掉了
  const keepFocus = (event: MouseEvent) => event.preventDefault();

  return (
    <div className="comment-compose">
      <form
        className="comment-form"
        onSubmit={(event) => {
          event.preventDefault();
          send();
        }}
      >
        <textarea
          ref={fieldRef}
          rows={1}
          maxLength={300}
          enterKeyHint="send"
          autoFocus={onCancel !== undefined}
          aria-label={label}
          aria-describedby={isDemo ? undefined : notice}
          placeholder={placeholder}
          value={text}
          readOnly={sending}
          onChange={(event) => write(event.target.value)}
          onKeyDown={handleKeyDown}
        />
        {onCancel && (
          <button className="comment-action" type="button" disabled={sending} onMouseDown={keepFocus} onClick={onCancel}>
            取消
          </button>
        )}
        <button className="comment-send label-lg" type="submit" disabled={isEmpty || sending} onMouseDown={keepFocus}>
          {sending ? '发送中' : '发送'}
        </button>
      </form>
      {!isDemo && <p id={notice} className="comment-notice">审核通过后，所有人都能看到你的昵称、头像和发言。主页公开设置不变。</p>}
      {problem && <p role="alert" className="notice-text">{problem}</p>}
    </div>
  );
}
