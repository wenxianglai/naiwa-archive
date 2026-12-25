// 哪天来过：近 12 周的日历。一列是一周，从星期一开始。按一格，上面就换成那一天。
import { Fragment } from 'react';
import type { DayAction, Period } from './activity';
import { ALL_DAYS, countSlots, longDate, mondayBefore, monthOf, shadeOf, slotOf } from './activity';
import { Ramp } from './Ramp';

interface CalendarProps {
  readonly actions: readonly DayAction[];
  readonly today: number;
  /** 正在看的那一天 */
  readonly day: number;
  readonly onShow: (day: number) => void;
}

export function Calendar({ actions, today, day, onShow }: CalendarProps) {
  const period: Period = { name: '12 周', first: today - ALL_DAYS + 1, days: ALL_DAYS, slotDays: 1 };
  const counts = countSlots(actions, period);
  const highest = Math.max(...counts);
  const firstMonday = mondayBefore(period.first);
  const mondays = Array.from({ length: Math.floor((today - firstMonday) / 7) + 1 }, (_, week) => firstMonday + week * 7);

  /** 有新的月份开始的那一周，上面写几月 */
  function monthAbove(monday: number): string {
    const month = monthOf(Math.min(monday + 6, today));
    return monday === firstMonday || month !== monthOf(monday - 1) ? `${month} 月` : '';
  }

  return (
    <section>
      <div className="head">
        <h2 className="title">哪天来过</h2>
        <Ramp />
      </div>
      <div className="calendar" role="img" aria-label={`近 12 周来过 ${counts.filter(Boolean).length} 天`}>
        {mondays.map((monday) => (
          <Fragment key={monday}>
            <span>{monthAbove(monday)}</span>
            {[0, 1, 2, 3, 4, 5, 6].map((weekday) => {
              const cell = monday + weekday;
              const times = counts[slotOf(period, cell)]; // 在这 12 周以外的日子没有
              if (times === undefined) return <i key={weekday} />;
              return (
                <i
                  key={weekday}
                  data-shade={shadeOf(times, highest)}
                  data-current={cell === day}
                  title={`${longDate(cell)} · ${times} 次`}
                  onClick={times > 0 ? () => onShow(cell) : undefined}
                />
              );
            })}
          </Fragment>
        ))}
      </div>
    </section>
  );
}
