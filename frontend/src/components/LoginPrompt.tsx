// 访客点赞或者评论时，请他先登录。这两样都记在账号里，所以没有登录时做不了
import type { MouseEvent } from 'react';
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { closeLoginPrompt, useLoginPrompt } from '../data/account';
import { Icon } from './Icon';

/** 从点赞或者评论去登录或注册时，带在历史的 state 里。登录以后替他点上赞，再回到原来的页面 */
export interface LoginErrand {
  /** 要点赞的图片。从评论来的没有这一项 */
  readonly like?: number;
  /** 离开原来的页面以后，走了几步 */
  readonly steps: number;
}

export function LoginPrompt() {
  const reason = useLoginPrompt();
  const location = useLocation();
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [lastReason, setLastReason] = useState(reason);
  const isComment = (reason ?? lastReason) === 'comment';

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (reason === null) dialog?.close();
    else {
      setLastReason(reason);
      if (!dialog?.open) dialog?.showModal();
    }
  }, [reason]);

  // 去登录了，或者按了返回
  useEffect(() => closeLoginPrompt, [location]);

  // 点外面的灰色背景也能关闭
  function handleClick(event: MouseEvent<HTMLDialogElement>) {
    if (event.target === dialogRef.current) closeLoginPrompt();
  }

  const errand: LoginErrand | undefined =
    reason === null ? undefined : { like: typeof reason === 'number' ? reason : undefined, steps: 1 };

  return (
    <dialog
      ref={dialogRef}
      className="login-prompt"
      inert={reason === null}
      aria-labelledby="login-prompt-title"
      onCancel={closeLoginPrompt}
      onClose={(event) => {
        // close 事件排队触发，不能关掉刚重新打开的提示。
        if (!event.currentTarget.open) closeLoginPrompt();
      }}
      onClick={handleClick}
    >
      <div className="login-prompt-body">
        <button className="login-prompt-close" type="button" aria-label="关闭" onClick={closeLoginPrompt}>
          <Icon name="close" />
        </button>
        {!isComment && <Icon name="thumb-up-filled" className="icon login-prompt-heart" />}
        <h2 className="headline-md" id="login-prompt-title">
          {isComment ? '登录以后就能参与评论' : '登录以后就能点赞'}
        </h2>
        <p className="body-md">{isComment ? '评论旁边会显示你的昵称和头像' : '点过赞的奶蛙都在“我的”里，换一台设备也找得到'}</p>
        <Link className="login-prompt-main label-lg" to="/login" state={errand}>
          登录
        </Link>
        <Link className="button label-lg" to="/signup" state={errand}>
          注册一个账号
        </Link>
      </div>
    </dialog>
  );
}
