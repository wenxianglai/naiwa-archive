import type { User } from '../data/api';
import { avatarOf } from '../data/api';

interface AvatarProps {
  readonly user: Pick<User, 'username' | 'avatar_id'>;
  readonly className?: string;
}

/** 用户的头像。没有选过头像的人，用名字的第一个字 */
export function Avatar({ user, className = 'avatar' }: AvatarProps) {
  return (
    <span className={className} aria-hidden="true">
      {user.avatar_id === null ? [...user.username][0] : <img src={avatarOf(user.avatar_id)} alt="" />}
    </span>
  );
}
