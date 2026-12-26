// 待审核上面的一行：模型看过以后分成的两组，和“一起通过”。模型没有看过时就没有这一行。
import { useState } from 'react';
import { Pick } from '../../components/LabelEditor';
import { count } from '../../format';
import { AcceptDialog } from './AcceptDialog';
import { desk, entriesIn, switchGroup } from './desk';
import { GROUPS, isIn } from './opinion';

export function Groups() {
  const { group, list, accepting } = desk.use();
  const [isOpen, setIsOpen] = useState(false);
  const [kept, setKept] = useState<ReadonlySet<string>>(new Set()); // 不小心关掉弹窗，再打开时还是留下的
  const entries = entriesIn('waiting');
  const unseen = entries.filter(({ model }) => !model).length;
  const clear = list.filter((entry) => isIn('clear', entry)); // 正在搜索时，只有找到的
  if (unseen === entries.length) return null;

  return (
    <div className="groups">
      <div className="picks" role="group" aria-label="模型怎么看">
        {GROUPS.map(([name, text]) => {
          const { length } = entries.filter((entry) => isIn(name, entry));
          return (
            <Pick key={name} isChosen={name === group} disabled={length === 0} onClick={() => switchGroup(name)}>
              {text}
              <small>{count(length)}</small>
            </Pick>
          );
        })}
      </div>
      {unseen > 0 && <p className="muted">有 {count(unseen)} 张模型还没看过</p>}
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
