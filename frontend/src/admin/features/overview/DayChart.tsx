// 近 14 天每天有多少点赞、新图片和新用户。
import type { FocusEvent } from 'react';
import { useState } from 'react';
import { ChartTable } from '../ChartTable';
import type { Day } from '../../data/api';
import { count } from '../../format';

const METRICS = [
  { key: 'likes', name: '点赞', unit: '个赞' },
  { key: 'pictures', name: '收录', unit: '张图片' },
  { key: 'users', name: '新用户', unit: '个新用户' },
] as const;

/** 坐标轴最高的格。0、一半和最高都是整数，最高那天的柱子也不会超过它 */
const axisTop = (highest: number) => Math.max(2, Math.ceil(highest / 2) * 2);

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
  const top = axisTop(Math.max(0, ...values));
  const total = values.reduce((sum, value) => sum + value, 0);

  // 键盘的焦点整个离开图表时，也回到显示今天
  function handleBlur(event: FocusEvent) {
    if (!event.currentTarget.contains(event.relatedTarget)) setHovered(null);
  }

  function dayLabel(index: number) {
    const { month, day } = dateParts(days[index]);
    if (index === today) return '今天';
    const isNewMonth = index === 0 || dateParts(days[index - 1]).month !== month;
    return isNewMonth ? `${month}/${day}` : String(day);
  }

  return (
    <section aria-label="近 14 天">
      <ChartTable
        label="近 14 天"
        columns={['日期', metric.name]}
        rows={days.map(({ date }, i) => [date, count(values[i])])}
        title={<>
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
          <p className="muted number" id="chart-total">
            近 14 天共 {count(total)} {metric.unit}
          </p>
        </>}
      >
        <div className="chart">
          <div className="axis" aria-hidden="true">
            <span id="axis-top">{count(top)}</span>
            <span id="axis-mid">{count(top / 2)}</span>
            <span id="axis-zero">0</span>
          </div>
          <div className="plot" id="chart-plot" onMouseLeave={() => setHovered(null)} onBlur={handleBlur}>
            <i className="grid-line" id="grid-mid" />
            <i className="grid-line" id="grid-top" />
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
                >
                  {index === shown && (
                    <span
                      className="bar__tip"
                      data-edge={index === 0 ? 'start' : index === today ? 'end' : ''}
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
                {dayLabel(index)}
              </span>
            ))}
          </div>
        </div>
      </ChartTable>
    </section>
  );
}
