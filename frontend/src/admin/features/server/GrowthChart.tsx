// 图片变多时，网站回答一次要多久。这些数字不是现在量的，是 backend/scripts/measure_growth.py 量好的。
import type { PointerEvent } from 'react';
import { useState } from 'react';
import { count } from '../../format';
import growth from './growth.json';

const LARGEST = growth.pictures[growth.pictures.length - 1];
const LIMIT = 100; // 毫秒，最上面的虚线

interface GrowthChartProps {
  readonly algorithm: 'related' | 'search' | 'rank' | 'paging';
}

export function GrowthChart({ algorithm }: GrowthChartProps) {
  const [hovered, setHovered] = useState<number | null>(null); // 鼠标停在第几个点
  const times = growth[algorithm];
  const shown = hovered ?? times.length - 1;
  const xOf = (index: number) => (growth.pictures[index] / LARGEST) * 100;
  const yOf = (index: number) => 100 - (times[index] / LIMIT) * 100;

  function handleMove(event: PointerEvent) {
    const { left, width } = event.currentTarget.getBoundingClientRect();
    const pictures = ((event.clientX - left) / width) * LARGEST;
    const distances = growth.pictures.map((size) => Math.abs(size - pictures));
    setHovered(distances.indexOf(Math.min(...distances)));
  }

  return (
    <div className="growth">
      <div className="growth-top">
        <h3>图片变多时</h3>
        <span className="number">
          <small>{count(growth.pictures[shown])} 张</small>
          {times[shown]} ms
        </span>
      </div>
      <div
        className="growth-plot"
        role="img"
        aria-label={`${count(LARGEST)} 张图片时 ${times[times.length - 1]} 毫秒`}
        onPointerMove={handleMove}
        onPointerLeave={() => setHovered(null)}
      >
        <small>{LIMIT} ms</small>
        <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
          <path d={times.map((_, index) => `${index ? 'L' : 'M'}${xOf(index)} ${yOf(index)}`).join('')} />
        </svg>
        <span className="pin" data-hovered={hovered !== null} style={{ left: `${xOf(shown)}%` }}>
          <i style={{ top: `${yOf(shown)}%` }} />
        </span>
      </div>
      <div className="growth-axis" aria-hidden="true">
        <span>0</span>
        <span>5 千</span>
        <span>1 万</span>
        <span>1.5 万</span>
        <span>2 万张</span>
      </div>
      <p className="note">
        {growth.measured.replaceAll('-', '.')} 在 {growth.database} 上量的
      </p>
    </div>
  );
}
