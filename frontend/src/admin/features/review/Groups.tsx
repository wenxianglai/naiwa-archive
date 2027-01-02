import { useState } from 'react';
import { count } from '../../format';
import { AcceptDialog } from './AcceptDialog';
import { QueueDropdown } from './QueueDropdown';
import { states, type Filters } from './filters';
import { ReviewOrder } from './ReviewFilters';
import { batchEntries, desk, entriesIn, filterBy, switchGroup } from './desk';
import { GROUPS, isIn } from './opinion';
import { RestoreBatch, type useRestoreJob } from './RestoreBatch';

export function Groups({ batch, showStatus }: { batch: ReturnType<typeof useRestoreJob>; showStatus: boolean }) {
  const { group, accepting, filters, analysis } = desk.use();
  const [isOpen, setIsOpen] = useState(false);
  const [kept, setKept] = useState<ReadonlySet<string>>(new Set()); // 不小心关掉弹窗，再打开时还是留下的
  const entries = entriesIn('waiting');
  const unseen = entries.filter(({ model, suggestion }) => !model && !suggestion).length;
  const clear = batchEntries().filter((entry) => isIn('clear', entry)); // 正在搜索时，只有找到的
  const hasOpinions = unseen < entries.length;
  const controls = showStatus && (batch.problem || (batch.job && batch.job.state !== 'idle'))
    ? <RestoreBatch {...batch} />
    : null;
  if (!entries.length) return controls;

  const statusChoices = GROUPS.map(([value, text]) => {
    const total = entries.filter((entry) => isIn(value, entry)).length;
    return {
      value,
      label: value === 'clear' ? '可通过' : value === 'rest' ? '要复核' : text,
      disabled: !total && value !== group,
      title: `${text} · ${count(total)} 张`,
    };
  });

  return (
    <div className="groups">
      <div className="queue-filters" role="group" aria-label="待审核筛选和排序">
        <QueueDropdown name="待审核分类" prefix={<span className="queue-filter-label">状态</span>}
          choices={statusChoices} value={group} change={switchGroup} />
        <ReviewOrder value={filters} change={filterBy} />
      </div>
      {analysis === 'cloud' && (
        <select className="queue-filter-trigger" aria-label="整理状态" value={filters.state}
          onChange={(event) => filterBy({ ...filters, state: event.target.value as Filters['state'] })}>
          {Object.entries(states).map(([value, text]) => <option key={value} value={value}>{text}</option>)}
        </select>
      )}
      {controls}
      {hasOpinions && unseen > 0 && <p className="muted">有 {count(unseen)} 张模型还没看过</p>}
      {clear.length > 0 && (
        <button
          className="button button-small"
          type="button"
          id="open-accept-many"
          disabled={accepting.size > 0}
          onClick={() => setIsOpen(true)}
        >
          一起通过 {count(clear.length)} 张
        </button>
      )}
      {isOpen && <AcceptDialog entries={clear} kept={kept} onKept={setKept} onClosed={() => setIsOpen(false)} />}
    </div>
  );
}
