// 访客点赞时，请他先登录。点赞记在账号里，所以没有登录时点不了
import type { MouseEvent } from 'react';
import { useEffect, useRef } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { closeLoginPrompt, useLoginPrompt } from '../data/account';
import { Icon } from './Icon';

/** 从点赞去登录或注册时，带在历史的 state 里。登录以后替他点上赞，再回到原来的页面 */
export interface LoginErrand {
  /** 要点赞的图片 */
  readonly like: number;
  /** 离开原来的页面以后，走了几步 */
  readonly steps: number;
}

export function LoginPrompt() {
  const pictureId = useLoginPrompt();
  const location = useLocation();
  const dialogRef = useRef<HTMLDialogElement | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (pictureId === null) dialog?.close();
    else if (!dialog?.open) dialog?.showModal();
  }, [pictureId]);

  // 去登录了，或者按了返回
  useEffect(() => closeLoginPrompt, [location]);

  // 点外面的灰色背景也能关闭
  function handleClick(event: MouseEvent<HTMLDialogElement>) {
    if (event.target === dialogRef.current) dialogRef.current?.close();
  }

  const errand: LoginErrand | undefined = pictureId === null ? undefined : { like: pictureId, steps: 1 };

  return (
    <dialog
      ref={dialogRef}
      className="login-prompt"
      aria-labelledby="login-prompt-title"
      onClose={closeLoginPrompt}
      onClick={handleClick}
    >
      <div className="login-prompt-body">
        <button className="login-prompt-close" type="button" aria-label="关闭" onClick={() => dialogRef.current?.close()}>
          <Icon name="close" />
        </button>
        <Icon name="heart-filled" className="icon login-prompt-heart" />
        <h2 className="headline-md" id="login-prompt-title">
          登录以后就能点赞
        </h2>
        <p className="body-md">点过赞的奶蛙都在“我的”里，换一台设备也找得到</p>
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
