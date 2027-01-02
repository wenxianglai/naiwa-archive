// 每一格做了什么：点赞、评论、收藏和投稿叠成一根柱子。停在一根柱子上时，上面的数字换成那一格的。
import type { FocusEvent } from 'react';
import { useState } from 'react';
import { ChartTable } from '../ChartTable';
import { Icon } from '../../../components/Icon';
import { count } from '../../format';
import type { ActionKind, DayAction, Period } from './activity';
import { axisTop, countSlots, slotName } from './activity';
import { SlotDates } from './SlotDates';

interface KindChartProps {
  readonly actions: readonly DayAction[];
  readonly kinds: readonly ActionKind[];
  readonly period: Period;
  /** 按了一根柱子 */
  readonly onPick?: (slot: number) => void;
}

export function KindChart({ actions, kinds, period, onPick }: KindChartProps) {
  const [hovered, setHovered] = useState<number | null>(null); // 鼠标或键盘停在第几格
  const totals = countSlots(actions, period);
  const top = axisTop(Math.max(...totals));
  const parts = kinds.map(({ kind, name, icon }) => {
    const own = actions.filter((action) => action.kind === kind);
    return { kind, name, icon, total: own.length, slots: countSlots(own, period) };
  });

  function handleBlur(event: FocusEvent) {
    if (!event.currentTarget.contains(event.relatedTarget)) setHovered(null);
  }

  return (
    <section aria-label="每天做了什么" className={parts.length === 1 ? 'likes-chart' : undefined}>
      <ChartTable
        label="动态统计"
        columns={['日期', ...parts.map(({ name }) => name)]}
        rows={totals.map((_, i) => [slotName(period, i), ...parts.map(({ slots }) => count(slots[i]))])}
        title={<>
          <h2 className="title">{period.slotDays === 1 ? '每天' : '每周'}{kinds.length === 1 ? '点赞' : '动态'}</h2>
          <div className="keys">
            {parts.map(({ kind, name, icon, total, slots }) => (
              <span className="key" key={kind} data-kind={kind}>
                {parts.length > 1 && <><Icon name={icon} />{name}</>}
                <b>{count(hovered === null ? total : slots[hovered])}</b>
              </span>
            ))}
          </div>
          <span className="when muted number">{hovered === null ? `近 ${period.name}` : slotName(period, hovered)}</span>
        </>}
      >
        <div className="chart">
          {parts.length > 1 && <div className="axis" aria-hidden="true">
            <span>{count(top)}</span>
            <span>{count(top / 2)}</span>
            <span>0</span>
          </div>}
          <div className="plot" onMouseLeave={() => setHovered(null)} onBlur={handleBlur}>
            {parts.length > 1 && <><i /><i /></>}
            {totals.map((_, slot) => (
              <button
                key={slot}
                className="bar"
                type="button"
                data-on={slot === (hovered ?? totals.length - 1)}
                data-dim={parts.length > 1 && hovered !== null && hovered !== slot}
                aria-label={[slotName(period, slot), ...parts.map(({ name, slots }) => `${name} ${slots[slot]}`)].join('，')}
                onMouseEnter={() => setHovered(slot)}
                onFocus={() => setHovered(slot)}
                onClick={() => onPick?.(slot)}
              >
                {parts.length === 1 && hovered === slot && <em>{count(totals[slot])} 次</em>}
                {parts
                  .filter(({ slots }) => slots[slot] > 0)
                  .map(({ kind, slots }) => (
                    <span key={kind} data-kind={kind} style={{ height: `${(slots[slot] / top) * 100}%` }} />
                  ))}
              </button>
            ))}
          </div>
          <SlotDates period={period} />
        </div>
      </ChartTable>
    </section>
  );
}
