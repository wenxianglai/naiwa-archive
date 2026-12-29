import type { AvatarList } from '../../../naiwa';
import { avatarOf } from '../../data/account';

interface AvatarChoicesProps {
  readonly avatars: AvatarList['data'] | null | undefined;
  readonly onRetry: () => void;
  /** null 是不用头像，undefined 表示当前用的是自定义头像 */
  readonly chosenId: number | null | undefined;
  readonly onChoose: (id: number | null) => void;
}

/** 可以选的官方头像 */
export function AvatarChoices({ avatars, onRetry, chosenId, onChoose }: AvatarChoicesProps) {
  if (avatars === undefined) {
    return (
      <div className="choices" role="status" aria-label="正在加载头像">
        {Array.from({ length: 6 }, (_, i) => (
          <span key={i} className="loading-shape" aria-hidden="true" />
        ))}
      </div>
    );
  }
  if (avatars === null) {
    return (
      <>
        <p className="hint notice-enter" role="alert">头像没有加载出来</p>
        <button className="button label-lg" type="button" onClick={onRetry}>
          再试一次
        </button>
      </>
    );
  }
  return (
    <div className="choices" role="group" aria-label="选择头像">
      {[{ id: null, name: '不用头像' }, ...avatars].map(({ id, name }) => (
        <button key={id} type="button" aria-label={name} aria-pressed={id === chosenId} onClick={() => onChoose(id)}>
          <img src={avatarOf({ avatar_id: id, custom_avatar: null })} alt="" />
        </button>
      ))}
    </div>
  );
}
