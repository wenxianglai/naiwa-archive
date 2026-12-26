// 最上面的一排人：选看谁的动态。
import type { RefObject } from 'react';
import { useLayoutEffect } from 'react';
import { Avatar } from '../../components/Avatar';
import type { User } from '../../data/api';
import { avatarOf } from '../../data/api';
import logo from '../../images/logo.svg';
import { useCollectionMotion } from '../../useCollectionMotion';

interface PeopleStripProps {
  readonly users: readonly User[];
  /** null 是所有人 */
  readonly chosen: User | null;
  readonly chosenRef: RefObject<HTMLButtonElement | null>;
  readonly onChoose: (user: User | null) => void;
}

export function PeopleStrip({ users, chosen, chosenRef, onChoose }: PeopleStripProps) {
  const faces = [...new Set(users.flatMap(({ avatar_id }) => avatar_id ?? []))].slice(0, 4).map(avatarOf);
  const peopleRef = useCollectionMotion('button > .avatar');

  // 人多的时候这一排放不下。从下面的图表打开一个人时，把这个人移到看得到的地方
  useLayoutEffect(() => {
    const tab = chosenRef.current!.getBoundingClientRect();
    const strip = chosenRef.current!.parentElement!;
    const { left, right, width } = strip.getBoundingClientRect();
    if (tab.left < left || tab.right > right) strip.scrollLeft += tab.left - left - (width - tab.width) / 2;
  }, [chosen, chosenRef]);

  return (
    <div className="people" role="tablist" aria-label="看谁" ref={peopleRef}>
      <button
        type="button"
        role="tab"
        aria-selected={chosen === null}
        ref={chosen === null ? chosenRef : undefined}
        onClick={() => onChoose(null)}
      >
        <span className="avatar four" aria-hidden="true">
          {(faces.length > 0 ? faces : [logo]).map((address) => (
            <img key={address} src={address} alt="" />
          ))}
        </span>
        所有人
      </button>
      {users.map((user) => (
        <button
          key={user.id}
          type="button"
          role="tab"
          aria-selected={user === chosen}
          ref={user === chosen ? chosenRef : undefined}
          onClick={() => onChoose(user)}
        >
          <Avatar user={user} />
          <span className="people-name">{user.username}</span>
        </button>
      ))}
    </div>
  );
}
