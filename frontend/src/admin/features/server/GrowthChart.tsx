import type { PointerEvent } from 'react';
import { useState } from 'react';
import { count } from '../../format';
import { ChartTable } from '../ChartTable';
import growth from './growth.json';

const LINES = [
  { id: 'search', name: '搜索', dash: '' },
  { id: 'rank', name: '排行', dash: '10 4' },
  { id: 'related', name: '相关奶蛙', dash: '3 4' },
  { id: 'paging', name: '翻页', dash: '8 3 2 3' },
] as const;

const largest = growth.pictures[growth.pictures.length - 1];
const limit = Math.ceil(Math.max(...LINES.flatMap(({ id }) => growth[id])) / 2) * 2;
const xOf = (index: number) => (growth.pictures[index] / largest) * 100;
const yOf = (ms: number) => 100 - (ms / limit) * 100;

export function GrowthChart() {
  const [hovered, setHovered] = useState<number | null>(null);
  const shown = hovered ?? growth.pictures.length - 1;

  function handleMove(event: PointerEvent) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    const pictures = ((event.clientX - left) / width) * largest;
    const distances = growth.pictures.map((size) => Math.abs(size - pictures));
    setHovered(distances.indexOf(Math.min(...distances)));
  }

  return (
    <section className="growth">
      <ChartTable
        title={<>
          <h2 className="title">图片变多时</h2>
          <p className="muted">{growth.measured.replaceAll('-', '.')} 在 {growth.database} 上量的</p>
        </>}
        label="各算法耗时（毫秒）"
        columns={['图片数', ...LINES.map(({ name }) => name + ' (ms)')]}
        rows={growth.pictures.map((size, i) => [count(size), ...LINES.map(({ id }) => growth[id][i])])}
      >
        <div
          className="growth-plot"
          role="img"
          aria-label={`不同图库大小下的算法耗时，纵轴为 0 到 ${limit} 毫秒`}
          onPointerMove={handleMove}
          onPointerLeave={() => setHovered(null)}
        >
          <small>{limit} ms</small>
          <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
            {LINES.map(({ id, dash }) => (
              <path
                key={id}
                strokeDasharray={dash}
                d={growth[id].map((ms, i) => `${i ? 'L' : 'M'}${xOf(i)} ${yOf(ms)}`).join(' ')}
              />
            ))}
          </svg>
          <span className="pin" data-hovered={hovered !== null} style={{ left: `${xOf(shown)}%` }}>
            {LINES.map(({ id }) => <i key={id} style={{ top: `${yOf(growth[id][shown])}%` }} />)}
          </span>
        </div>
        <div className="growth-axis" aria-hidden="true">
          {[0, 1, 2, 3, 4].map((tick) => <span key={tick}>{count(largest * tick / 4)}</span>)}
        </div>
        <div className="legend">
          <b>{count(growth.pictures[shown])} 张</b>
          {LINES.map(({ id, name, dash }) => (
            <span key={id}>
              <svg width="28" height="4" aria-hidden="true">
                <path d="M0 2H28" stroke="currentColor" strokeWidth="2" strokeDasharray={dash} />
              </svg>
              {name} {growth[id][shown]} ms
            </span>
          ))}
        </div>
      </ChartTable>
    </section>
  );
}
