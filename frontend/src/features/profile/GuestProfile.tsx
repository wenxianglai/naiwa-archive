import { useEffect, useRef } from 'react';
import { Link } from 'react-router-dom';
import { ProfileEmptyState } from './ProfileEmptyState';

interface GuestProfileProps {
  /** 刚刚发生的事，例如“已经退出登录”。没有就是空的 */
  readonly news: string;
}

/** 没有登录时的个人主页 */
export function GuestProfile({ news }: GuestProfileProps) {
  const titleRef = useRef<HTMLHeadingElement | null>(null);

  // 原来的按钮都不在了，所以焦点放在标题上，读屏软件会念出发生了什么
  useEffect(() => {
    if (news) titleRef.current?.focus();
  }, [news]);

  return (
    <ProfileEmptyState>
      <h1 ref={titleRef} tabIndex={-1} className={news ? 'notice-enter' : undefined}>
        {news || '你还没有登录'}
      </h1>
      <p>点过赞的奶蛙都留在账号里，换一台设备也找得到。</p>
      <div className="empty-actions label-lg">
        <Link className="button" to="/login">
          登录
        </Link>
        <Link className="button" to="/signup">
          注册账号
        </Link>
      </div>
    </ProfileEmptyState>
  );
}
