import { useState } from 'react';
import { Pick } from '../../components/LabelEditor';
import { count } from '../../format';
import { AcceptDialog } from './AcceptDialog';
import { batchEntries, desk, entriesIn, openEntry, switchGroup } from './desk';
import { GROUPS, isIn } from './opinion';
import { RestoreBatch, useRestoreJob } from './RestoreBatch';

export function Groups() {
  const state = desk.use();
  const { group, filters, shown, accepting, pinned } = state;
  const batch = useRestoreJob();
  const [isOpen, setIsOpen] = useState(false);
  const [kept, setKept] = useState<ReadonlySet<string>>(new Set()); // 不小心关掉弹窗，再打开时还是留下的
  const entries = entriesIn('waiting');
  const scanned = entries.filter(({ model }) => model).length;
  const doubtful = entries.filter(({ model }) => model?.answer === 'no').length;
  const unsure = entries.filter(({ model }) => model?.answer === 'unsure').length;
  const list = batchEntries(state);
  const clear = list.filter((entry) => isIn('clear', entry));
  const hasRestore = entries.some((entry) => isIn('restore', entry));
  if (!entries.length) return <RestoreBatch {...batch} />;

  return (
    <div className="groups">
      <RestoreBatch {...batch} />
      <div className="review-progress">
        <b>模型已扫描 {count(scanned)} / {count(entries.length)}</b>
        <progress aria-label="待审核图片扫描进度" value={scanned} max={entries.length} />
        <span>可能不是奶蛙 {count(doubtful)}</span>
        <span>存疑 {count(unsure)}</span>
        <span className="muted">结果仅供参考，通过或退回由你决定。</span>
      </div>
      <div className="picks" role="group" aria-label="待审核分类">
        {GROUPS.map(([name, text]) => {
          if (name === 'restore' && !hasRestore) return null;
          const { length } = entries.filter((entry) => isIn(name, entry));
          return (
            <Pick key={name} isChosen={name === group} disabled={length === 0} onClick={() => switchGroup(name)}>
              {text}
              <small>{count(length)}</small>
            </Pick>
          );
        })}
      </div>
      {filters.order === 'priority' && list.length > 0 && list[0] !== shown && (
        <button type="button" className="text-button" onClick={() => openEntry(list[0])}>查看首张</button>
      )}
      {pinned && <p className="muted">当前图片已不符合筛选，切图后移出本组。</p>}
      {clear.length > 0 && (
        <button
          className="button button-small"
          type="button"
          id="open-accept-many"
          disabled={batch.blocked || accepting.size > 0}
          onClick={() => setIsOpen(true)}
        >
          一起通过 {count(clear.length)} 张
        </button>
      )}
      {isOpen && <AcceptDialog entries={clear} kept={kept} onKept={setKept} onClosed={() => setIsOpen(false)} />}
    </div>
  );
}
