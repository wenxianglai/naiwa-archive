// 最上面的一排人：选看谁的动态。
import type { RefObject } from 'react';
import { useLayoutEffect } from 'react';
import { Avatar } from '../../components/Avatar';
import type { User } from '../../data/api';
import { useCollectionMotion } from '../../useCollectionMotion';

interface PeopleStripProps {
  readonly users: readonly User[];
  /** null 是所有人 */
  readonly chosen: User | null;
  readonly chosenRef: RefObject<HTMLButtonElement | null>;
  readonly onChoose: (user: User | null) => void;
}

export function PeopleStrip({ users, chosen, chosenRef, onChoose }: PeopleStripProps) {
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
        <span className="avatar everyone" aria-hidden="true">
          <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.6">
            <circle cx="9" cy="8" r="3.25" />
            <path d="M1.5 20v-2c0-5.6 15-5.6 15 0v2zM15 4.75a3.25 3.25 0 0 1 0 6.5M18 14.5c3 .7 4.5 1.75 4.5 3.5v2h-3" />
          </svg>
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
