import { useMemo } from 'react';
import type { Entry } from '../../data/api';
import { useDraftVersion } from '../../data/drafts';
import { count } from '../../format';
import { defaults, orders, progress, states, type Filters } from './filters';

interface Props {
  entries: readonly Entry[];
  visible: number;
  value: Filters;
  change: (filters: Filters) => void;
  disabled?: boolean;
}

export function ReviewFilters({ entries, visible, value, change, disabled }: Props) {
  const version = useDraftVersion();
  const stats = useMemo(() => progress(entries), [entries, version]);
  const percent = entries.length ? Math.floor(stats.tagged * 100 / entries.length) : 0;
  const active = value.tag || value.series || value.order !== 'queue' || value.state !== 'all';
  function menu(field: 'tag' | 'series', label: string) {
    const current = value[field];
    const options = stats[field];
    return (
      <select aria-label={label + '筛选'} value={current}
        onChange={(e) => change({ ...value, [field]: e.target.value })}>
        <option value="">全部{label}</option>
        {current && !options.includes(current) && <option value={current}>{current}（0）</option>}
        {options.map((name) => <option key={name}>{name}</option>)}
      </select>
    );
  }
  return (
    <fieldset className="review-filters" disabled={disabled}>
      <div className="review-progress">
        <b>标签进度 {percent}%</b>
        <progress aria-label="待审核图片标签进度" value={stats.tagged} max={entries.length || 1} />
        <span>已标 {count(stats.tagged)} / {count(entries.length)}</span>
        <span>未标 {count(entries.length - stats.tagged)}</span>
        <span>已设合集 {count(stats.grouped)}</span>
        <span>疑似重复 {count(stats.duplicates)}</span>
      </div>
      <select aria-label="整理状态" value={value.state}
        onChange={(e) => change({ ...value, state: e.target.value as Filters['state'] })}>
        {Object.entries(states).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select>
      {menu('tag', '标签')}
      {menu('series', '合集')}
      <select aria-label="待审排序" value={value.order}
        onChange={(e) => change({ ...value, order: e.target.value as Filters['order'] })}>
        {Object.entries(orders).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select>
      {value.order === 'random' && <button type="button" className="text-button"
        onClick={() => change({ ...value, seed: value.seed + 1 })}>重新打乱</button>}
      {active && <button type="button" className="text-button" onClick={() => change(defaults)}>重置筛选</button>}
      <span className="muted">当前 {count(visible)} 张</span>
    </fieldset>
  );
}
