import { useMemo } from 'react';
import { Icon } from '../../../components/Icon';
import type { Entry } from '../../data/api';
import { useDraftVersion } from '../../data/drafts';
import { names } from '../../data/library';
import { count } from '../../format';
import { reviewDefaults, orders, progress, reviewNames, states, type Filters } from './filters';
import { QueueDropdown } from './QueueDropdown';

export function useReviewOptions(entries: readonly Entry[]) {
  const version = useDraftVersion();
  const known = names.use();
  return useMemo(() => {
    const stats = progress(entries);
    return { stats, choices: reviewNames(known, stats), total: entries.length, version };
  }, [entries, known, version]);
}

interface Props {
  options: ReturnType<typeof useReviewOptions>;
  visible: number;
  value: Filters;
  initial?: Filters;
  change: (filters: Filters) => void;
  disabled?: boolean;
  compact?: boolean;
}

const orderChoices = (Object.keys(orders) as Filters['order'][]).map((value) => ({ value, label: orders[value] }));

export function ReviewOrder({ value, change, disabled }: Pick<Props, 'value' | 'change' | 'disabled'>) {
  return (
    <QueueDropdown name="待审排序" prefix={<Icon name="sort" />}
      choices={orderChoices} value={value.order} change={(order) => change({ ...value, order })} disabled={disabled} />
  );
}

export function ReviewFilters({ options, visible, value, initial = reviewDefaults, change, disabled, compact }: Props) {
  const { stats, choices, total } = options;
  const percent = total ? Math.floor(stats.tagged * 100 / total) : 0;
  const active = value.tag || value.series || value.order !== initial.order || value.state !== 'all';
  function menu(field: 'tag' | 'series', label: string) {
    const current = value[field];
    const used = new Set(stats[field]);
    const labels = choices[field].map(({ name }) => name);
    // 当前筛选的最后一张图片改名后，保留选项，避免误显示成“全部”。
    if (current && !labels.includes(current)) labels.push(current);
    if (!compact) return (
      <select aria-label={label + '筛选'} value={current}
        onChange={(e) => change({ ...value, [field]: e.target.value })}>
        <option value="">全部{label}</option>
        {labels.map((name) => (
          <option key={name} value={name}>{name}{!used.has(name) && '（0）'}</option>
        ))}
      </select>
    );
    return (
      <QueueDropdown name={label + '筛选'} prefix={<span className="queue-filter-label">{label}</span>}
        choices={[{ value: '', label: '全部' }, ...labels.map((name) => ({
          value: name, label: used.has(name) ? name : name + '（0）',
        }))]}
        value={current} change={(next) => change({ ...value, [field]: next })} disabled={disabled} />
    );
  }
  return (
    <fieldset className="review-filters" disabled={disabled}>
      {!compact && (
        <>
          <div className="review-progress">
            <b>标签进度 {percent}%</b>
            <progress aria-label="待审核图片标签进度" value={stats.tagged} max={total || 1} />
            <span>已标 {count(stats.tagged)} / {count(total)}</span>
            <span>未标 {count(total - stats.tagged)}</span>
            <span>已设合集 {count(stats.grouped)}</span>
            <span>疑似重复 {count(stats.duplicates)}</span>
          </div>
          <select aria-label="整理状态" value={value.state}
            onChange={(e) => change({ ...value, state: e.target.value as Filters['state'] })}>
            {Object.entries(states).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
          </select>
        </>
      )}
      {menu('tag', '标签')}
      {menu('series', '合集')}
      {!compact && (<select aria-label="待审排序" value={value.order}
        onChange={(e) => change({ ...value, order: e.target.value as Filters['order'] })}>
        {Object.entries(orders).map(([key, text]) => <option key={key} value={key}>{text}</option>)}
      </select>)}
      {value.order === 'random' && <button type="button" className="text-button"
        onClick={() => change({ ...value, seed: value.seed + 1 })}>重新打乱</button>}
      {active && <button type="button" className="text-button" onClick={() => change(initial)}>重置筛选</button>}
      {!compact && <span className="muted">当前 {count(visible)} 张</span>}
    </fieldset>
  );
}
