import { useState } from 'react';
import { Pick } from '../../components/LabelEditor';
import { waitingImageOf } from '../../data/api';
import { count } from '../../format';
import { AcceptDialog } from './AcceptDialog';
import { desk, entriesIn, switchGroup } from './desk';
import { GROUPS, isIn } from './opinion';
import { RestoreBatch, useRestoreJob } from './RestoreBatch';

export function Groups() {
  const { group, list, accepting } = desk.use();
  const batch = useRestoreJob();
  const [isOpen, setIsOpen] = useState(false);
  const [kept, setKept] = useState<ReadonlySet<string>>(new Set()); // 不小心关掉弹窗，再打开时还是留下的
  const entries = entriesIn('waiting');
  const unseen = entries.filter(({ model }) => !model).length;
  const clear = list.filter((entry) => isIn('clear', entry)); // 正在搜索时，只有找到的
  const hasOpinions = unseen < entries.length;
  const hasRestore = entries.some((entry) => isIn('restore', entry));
  if (!hasOpinions && !hasRestore) return <RestoreBatch {...batch} />;

  return (
    <div className="groups">
      <RestoreBatch {...batch} />
      <div className="picks" role="group" aria-label="待审核分类">
        {GROUPS.map(([name, text]) => {
          if (name === 'all') return null;
          if (name === 'restore' ? !hasRestore : !hasOpinions) return null;
          const items = entries.filter((entry) => isIn(name, entry));
          const preview = items[0];
          return (
            <Pick key={name} isChosen={name === group} disabled={items.length === 0} onClick={() => switchGroup(name)}>
              {preview && <img className="group-thumb" src={waitingImageOf(preview.digest)} alt="" width="24" height="24" />}
              {text}
              <small>{count(items.length)}</small>
            </Pick>
          );
        })}
      </div>
      {hasOpinions && unseen > 0 && <p className="muted">有 {count(unseen)} 张模型还没看过</p>}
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
