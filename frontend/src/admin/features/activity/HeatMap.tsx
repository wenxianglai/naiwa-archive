// 谁在什么时候来：一行是一个人，一格是一天或者一周，次数越多圆点越大。
import { useMemo, useState } from 'react';
import { Avatar } from '../../components/Avatar';
import type { User } from '../../data/api';
import { count } from '../../format';
import type { DayAction, Period } from './activity';
import { countSlots, shadeOf, slotName, slotOf } from './activity';
import { Ramp } from './Ramp';
import { SlotDates } from './SlotDates';

const ROWS = 12;
const MORE_ROWS = 50; // 按一次“查看更多”再出现几个人

interface HeatMapProps {
  readonly actions: readonly DayAction[];
  readonly users: readonly User[];
  readonly period: Period;
  /** 按了一个人，或者这个人的一格。那一格是空的时，没有 day */
  readonly onOpen: (user: User, day?: number) => void;
}

export function HeatMap({ actions, users, period, onOpen }: HeatMapProps) {
  const [shown, setShown] = useState(ROWS);
  const [hovered, setHovered] = useState(''); // 鼠标停着的那一格：谁、哪一天、几次
  const rows = useMemo(() => {
    const actionsOf = new Map<number, DayAction[]>(users.map(({ id }) => [id, []]));
    for (const action of actions) actionsOf.get(action.user)!.push(action);
    return users
      .map((user) => {
        const own = actionsOf.get(user.id)!;
        return { user, own, slots: countSlots(own, period) };
      })
      .sort((a, b) => b.own.length - a.own.length);
  }, [actions, users, period]);
  const highest = Math.max(...rows.map(({ slots }) => Math.max(...slots)));

  return (
    <section className="section">
      <div className="head">
        <h2 className="title">谁在什么时候来</h2>
        <div className="heat-key">
          <span className="number">{hovered}</span>
          <Ramp />
        </div>
      </div>
      <div className="heat" onMouseLeave={() => setHovered('')}>
        {rows.slice(0, shown).map(({ user, own, slots }) => (
          <div className="heat-row" key={user.id}>
            <button
              className="heat-user"
              type="button"
              aria-label={`${user.username}，${own.length} 次`}
              onClick={() => onOpen(user)}
            >
              <Avatar user={user} />
              <b>{user.username}</b>
            </button>
            <div className="cells" aria-hidden="true">
              {slots.map((times, slot) => (
                <i
                  key={slot}
                  data-shade={shadeOf(times, highest)}
                  onMouseEnter={() => setHovered(`${user.username} · ${slotName(period, slot)} · ${times} 次`)}
                  onClick={() => onOpen(user, own.filter(({ day }) => slotOf(period, day) === slot).pop()?.day)}
                />
              ))}
            </div>
            <span className="heat-total">{count(own.length)}</span>
          </div>
        ))}
        <div className="heat-row">
          <span />
          <SlotDates period={period} />
          <span />
        </div>
      </div>
      {shown < rows.length && (
        <button className="button button-quiet button-small heat-more" type="button" onClick={() => setShown(shown + MORE_ROWS)}>
          查看更多
        </button>
      )}
    </section>
  );
}
