import { useEffect, useState } from 'react';
import type { AvatarList } from '../../../naiwa';
import { avatarOf } from '../../data/account';
import { api } from '../../data/api';

interface AvatarChoicesProps {
  /** null 是不用头像 */
  readonly chosenId: number | null;
  readonly onChoose: (id: number | null) => void;
}

/** 可以选的官方头像。接口没有上传，见 docs/ACCOUNTS.md */
export function AvatarChoices({ chosenId, onChoose }: AvatarChoicesProps) {
  const [avatars, setAvatars] = useState<AvatarList['data']>([]);
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading');

  function load() {
    setStatus('loading');
    api.avatars().then(
      ({ data }) => {
        setAvatars(data);
        setStatus('ready');
      },
      () => setStatus('failed'),
    );
  }
  useEffect(load, []);

  if (status === 'loading') return <p className="hint">正在加载…</p>;
  if (status === 'failed') {
    return (
      <>
        <p className="hint">头像没有加载出来</p>
        <button className="button label-lg" type="button" onClick={load}>
          再试一次
        </button>
      </>
    );
  }
  return (
    <div className="choices" role="group" aria-label="选择头像">
      {[{ id: null, name: '不用头像' }, ...avatars].map(({ id, name }) => (
        <button key={id} type="button" aria-label={name} aria-pressed={id === chosenId} onClick={() => onChoose(id)}>
          <img src={avatarOf({ avatar_id: id })} alt="" />
        </button>
      ))}
    </div>
  );
}
