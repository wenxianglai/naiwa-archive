// 近 14 天每天有多少点赞、新图片和新用户。
import type { FocusEvent } from 'react';
import { useState } from 'react';
import type { Day } from '../../data/api';
import { count } from '../../format';

const METRICS = [
  { key: 'likes', name: '点赞', unit: '个赞' },
  { key: 'pictures', name: '收录', unit: '张图片' },
  { key: 'users', name: '新用户', unit: '个新用户' },
] as const;

/** 刻度按 1、2、5 的倍数取整，数据较少时仍显示整数。 */
function axisTicks(highest: number) {
  const target = Math.max(1, highest / 4);
  const magnitude = 10 ** Math.floor(Math.log10(target));
  const step = [1, 2, 5, 10].map((unit) => unit * magnitude).find((value) => value >= target) ?? 10 * magnitude;
  const intervals = Math.max(2, Math.ceil(highest / step));
  return Array.from({ length: intervals + 1 }, (_, index) => (intervals - index) * step);
}

/** 'YYYY-MM-DD' 的月和日，不经过 Date 的时区换算 */
function dateParts({ date }: Day) {
  const [, month, day] = date.split('-').map(Number);
  return { month: month!, day: day! };
}

export function DayChart({ days }: { days: readonly Day[] }) {
  const [metric, setMetric] = useState<(typeof METRICS)[number]>(METRICS[0]);
  const [hovered, setHovered] = useState<number | null>(null); // 鼠标或键盘停在第几根柱子上，没有就显示今天的
  const today = days.length - 1;
  const shown = hovered ?? today;
  const values = days.map((day) => day[metric.key]);
  const ticks = axisTicks(Math.max(0, ...values));
  const top = ticks[0]!;

  // 键盘的焦点整个离开图表时，也回到显示今天
  function handleBlur(event: FocusEvent) {
    if (!event.currentTarget.contains(event.relatedTarget)) setHovered(null);
  }

  return (
    <section className="overview-activity" aria-labelledby="overview-activity-heading">
      <div className="day-chart-header">
        <h2 className="title" id="overview-activity-heading">趋势</h2>
        <div className="tabs" role="tablist" aria-label="看哪个数字">
          {METRICS.map((entry) => (
            <button
              key={entry.key}
              type="button"
              role="tab"
              data-metric={entry.key}
              aria-selected={entry === metric}
              onClick={() => {
                setMetric(entry);
                setHovered(null);
              }}
            >
              {entry.name}
            </button>
          ))}
        </div>
      </div>
      <div className="chart">
        <div className="axis" aria-hidden="true">
          {ticks.map((tick) => <span key={tick}>{count(tick)}</span>)}
        </div>
        <div className="plot" id="chart-plot" onMouseLeave={() => setHovered(null)} onBlur={handleBlur}>
          <div className="day-chart-grid" aria-hidden="true">
            {ticks.map((tick) => <i key={tick} />)}
          </div>
          {values.map((value, index) => {
            const { month, day } = dateParts(days[index]);
            const height = `${(value / top) * 100}%`;
            return (
              <button
                key={days[index].date}
                type="button"
                className="bar"
                data-on={index === shown}
                data-empty={value === 0}
                // 读屏幕的人听到的是“12 月 24 日”，不是把 12.24 当成小数来念
                aria-label={`${month} 月 ${day} 日，${count(value)} ${metric.unit}`}
                onMouseEnter={() => setHovered(index)}
                onFocus={() => setHovered(index)}
                onClick={() => setHovered(index)}
              >
                {index === hovered && (
                  <span
                    className="bar__tip"
                    aria-hidden="true"
                    data-edge={index < 3 ? 'start' : index > today - 3 ? 'end' : ''}
                    style={{ bottom: value === 0 ? '10px' : `calc(${height} + 8px)` }}
                  >
                    {index === today ? '今天' : `${month}/${day}`} · {count(value)} {metric.unit}
                  </span>
                )}
                <span className="bar__fill" style={{ height: value === 0 ? '2px' : height }} />
              </button>
            );
          })}
        </div>
        <div className="days" id="chart-days" aria-hidden="true">
          {days.map(({ date }, index) => (
            <span key={date} data-on={index === shown}>
              {dateParts(days[index]).day}
            </span>
          ))}
        </div>
      </div>
    </section>
  );
}
