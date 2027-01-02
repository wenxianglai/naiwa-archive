import { useState } from 'react';
import type { User } from '../data/api';
import { avatarOf, userAvatarOf } from '../data/api';

interface AvatarProps {
  readonly user: Pick<User, 'username' | 'avatar_id'> & Partial<Pick<User, 'id' | 'has_custom_avatar'>>;
  readonly className?: string;
}

/** 用户的头像。没有选过头像的人，用名字的第一个字 */
export function Avatar({ user, className = 'avatar' }: AvatarProps) {
  const [failed, setFailed] = useState<string>();
  const src = user.has_custom_avatar && user.id ? userAvatarOf(user.id)
    : user.avatar_id === null ? undefined : avatarOf(user.avatar_id);
  return (
    <span className={className} aria-hidden="true">
      {src && failed !== src ? <img src={src} alt="" onError={() => setFailed(src)} /> : [...user.username][0]}
    </span>
  );
}
