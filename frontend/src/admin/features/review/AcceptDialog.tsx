// 一起通过以前看一眼：模型觉得是奶蛙的图片都在这里，按它选的合集分开。
import { useRef, useState } from 'react';
import { Dialog, DialogHeader } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import type { Entry } from '../../data/api';
import { waitingImageOf } from '../../data/api';
import { count } from '../../format';
import { acceptTogether } from './desk';
import { labelsFor } from './opinion';
import { observeThumbnail } from './thumbnail';

/** 合集和里面的图片，多的在前面 */
function groupBySeries(entries: readonly Entry[]) {
  const groups = new Map<string, Entry[]>();
  for (const entry of entries) {
    const name = labelsFor(entry).series ?? '没有合集';
    groups.set(name, [...(groups.get(name) ?? []), entry]);
  }
  return [...groups].sort((a, b) => b[1].length - a[1].length);
}

interface AcceptDialogProps {
  readonly entries: readonly Entry[];
  /** 留在队列里、先不通过的图片的 digest */
  readonly kept: ReadonlySet<string>;
  readonly onKept: (kept: ReadonlySet<string>) => void;
  readonly onClosed: () => void;
}

export function AcceptDialog({ entries, kept, onKept, onClosed }: AcceptDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [groups] = useState(() => groupBySeries(entries)); // 打开以后，队列变了也不跟着变
  const chosen = groups.flatMap(([, some]) => some).filter(({ digest }) => !kept.has(digest));

  function toggle(digest: string) {
    const next = new Set(kept);
    if (!next.delete(digest)) next.add(digest);
    onKept(next);
  }
  async function accept() {
    dialogRef.current?.close(); // 通过几百张要好一会儿，这时可以接着看别的
    onClosed(); // 队列一下子空了时，弹窗会先被拿掉，收不到 close 事件
    await acceptTogether(chosen);
  }

  return (
    <Dialog className="dialog dialog-wall" aria-labelledby="wall-title" ref={dialogRef} onClosed={onClosed}>
      <DialogHeader icon="review" id="wall-title">一起通过</DialogHeader>
      <div className="dialog-body wall-body">
        <p className="muted">不对的点一下，它会留在队列里。下面的小字是标签</p>
        {groups.map(([name, some]) => (
          <section key={name}>
            <h3 className="title-small">
              {name}
              <small>{count(some.length)}</small>
            </h3>
            <div className="wall">
              {some.map((entry) => (
                <button
                  key={entry.digest}
                  type="button"
                  data-id={entry.digest}
                  aria-pressed={kept.has(entry.digest)}
                  aria-label={`留下 ${entry.name}`}
                  onClick={() => toggle(entry.digest)}
                >
                  <img ref={observeThumbnail} data-src={waitingImageOf(entry.digest)} alt="" decoding="async" />
                  <small>{kept.has(entry.digest) ? '留下' : labelsFor(entry).tag.join('、')}</small>
                </button>
              ))}
            </div>
          </section>
        ))}
        <div className="dialog-foot">
          <PressButton className="button" id="accept-many" disabled={chosen.length === 0} onPress={accept}>
            通过 {count(chosen.length)} 张
          </PressButton>
        </div>
      </div>
    </Dialog>
  );
}
