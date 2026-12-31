// 一天里的 24 个小时，每个小时有几次。平时写着最多的那个小时，停在别的柱子上时写那一根的。
import type { FocusEvent } from 'react';
import { useState } from 'react';
import { ChartTable } from '../ChartTable';
import { count } from '../../format';
import type { DayAction } from './activity';

export function HourChart({ title, actions }: { title: string; actions: readonly DayAction[] }) {
  const [hovered, setHovered] = useState<number | null>(null);
  const hours = Array<number>(24).fill(0);
  for (const { minute } of actions) hours[Math.floor(minute / 60)] += 1;
  const highest = Math.max(...hours);
  const lit = hovered ?? hours.indexOf(highest);

  function handleBlur(event: FocusEvent) {
    if (!event.currentTarget.contains(event.relatedTarget)) setHovered(null);
  }

  return (
    <section className="hours">
      <ChartTable
        label={title}
        columns={['几点', '次数']}
        rows={hours.map((times, hour) => [`${hour} 点`, count(times)])}
        title={<>
          <h2 className="title">{title}</h2>
          <span className="muted number"><b>{lit} 点</b> {count(hours[lit])} 次</span>
        </>}
      >
        <div className="chart">
          <div className="plot" onMouseLeave={() => setHovered(null)} onBlur={handleBlur}>
            {hours.map((times, hour) => {
              const height = `${(times / highest) * 84}%`; // 上面要留出写数字的地方
              return (
                <button
                  key={hour}
                  className="bar"
                  type="button"
                  data-on={hour === lit}
                  aria-label={`${hour} 点，${times} 次`}
                  onMouseEnter={() => setHovered(hour)}
                  onFocus={() => setHovered(hour)}
                >
                  <span style={{ height }} />
                  {hour === lit && <em style={{ bottom: height }}>{count(times)}</em>}
                </button>
              );
            })}
          </div>
          <div className="days" aria-hidden="true">
            {hours.map((_, hour) => (
              <span key={hour}>{(hour % 6 === 0 || hour === 23) && `${hour}:00`}</span>
            ))}
          </div>
        </div>
      </ChartTable>
    </section>
  );
}
