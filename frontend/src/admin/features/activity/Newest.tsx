// 刚刚：最新的五件事。按一下，看这个人那一天的动态。
import { Icon } from '../../../components/Icon';
import { Avatar } from '../../components/Avatar';
import type { User } from '../../data/api';
import { nameWith, thumbOf } from '../../data/library';
import type { DayAction } from './activity';
import { clock, KINDS, shortDate } from './activity';

interface NewestProps {
  /** 新的在最后 */
  readonly actions: readonly DayAction[];
  readonly users: readonly User[];
  readonly today: number;
  readonly onOpen: (user: User, day: number) => void;
}

export function Newest({ actions, users, today, onOpen }: NewestProps) {
  return (
    <section>
      <div className="head">
        <h2 className="title">刚刚</h2>
      </div>
      {actions
        .slice(-5)
        .reverse()
        .map(({ user: id, picture, kind, day, minute, at }, index) => {
          const user = users.find((entry) => entry.id === id)!;
          const { name, icon } = KINDS.find((entry) => entry.kind === kind)!;
          const time = day === today ? clock(minute) : `${shortDate(day)} ${clock(minute)}`;
          const elapsed = Math.floor((Date.now() - Date.parse(at)) / 60000);
          const displayTime = elapsed < 1 ? '刚刚' : elapsed < 60 ? `${elapsed} 分钟前` : time;
          return (
            <button
              key={index}
              className="now"
              type="button"
              aria-label={`${user.username}，${time} ${name} ${nameWith(picture)}`}
              onClick={() => onOpen(user, day)}
            >
              <span className="now-face" data-kind={kind}>
                <Avatar user={user} />
                <span>
                  <Icon name={icon} />
                </span>
              </span>
              <b>
                {user.username}
                <small>{name}了 {nameWith(picture)}</small>
              </b>
              <img src={thumbOf(picture)} alt="" />
              <small title={time}>{displayTime}</small>
            </button>
          );
        })}
    </section>
  );
}
