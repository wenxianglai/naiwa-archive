import { useEffect, useState } from 'react';
import { api } from '../../data/api';

// 两个审核队列只带用户编号。缺少头像时仍可正常审核。
export function useAuthorAvatars(hasRows: boolean) {
  const [avatars, setAvatars] = useState<ReadonlyMap<number, number | null>>(new Map());
  useEffect(() => {
    if (!hasRows) return;
    let active = true;
    api.users().then((users) => {
      if (active) setAvatars(new Map(users.map(({ id, avatar_id }) => [id, avatar_id])));
    }).catch(() => {});
    return () => { active = false; };
  }, [hasRows]);
  return avatars;
}
