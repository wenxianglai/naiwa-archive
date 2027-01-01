// 换封面的弹窗：按一张图片就换上。
import { useRef } from 'react';
import { CloseButton, Dialog } from '../../components/Dialog';
import type { Kind, Picture } from '../../data/api';
import { LibraryCover } from '../../components/LibraryCover';
import { chooseCovers, chosenCovers, useSavedCovers } from '../../data/covers';
import { nameOf } from '../../format';
import { say } from '../../messages';
import type { Category } from './useCategories';

interface CoverDialogProps {
  readonly kind: Kind;
  readonly category: Category;
  /** 可以选的图片 */
  readonly pictures: readonly Picture[];
  /** 换第几格，第一格是 0 */
  readonly slot: number;
  readonly onClosed: () => void;
}

export function CoverDialog({ kind, category: { name, covers }, pictures, slot, onClosed }: CoverDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const before = chosenCovers(useSavedCovers(), kind, name);

  function change(ids: readonly number[], said: string) {
    chooseCovers(kind, name, ids);
    dialogRef.current?.close();
    say(said, () => chooseCovers(kind, name, before));
  }
  function choose(id: number) {
    const ids = covers.map((picture) => picture.id);
    const other = ids.indexOf(id);
    if (other !== -1) ids[other] = ids[slot]; // 已经在另一格里，就换个位置，不然同一张会出现两次
    ids[slot] = id;
    change(ids, '封面已换，仅本机预览');
  }

  return (
    <Dialog className="dialog dialog-cover" aria-labelledby="cover-title" ref={dialogRef} onClosed={onClosed}>
      <div className="dialog-head">
        <h2 id="cover-title">{kind === 'tag' ? '选择趋势封面' : `选择第 ${slot + 1} 张封面`}</h2>
        <CloseButton />
      </div>
      <div className="dialog-body">
        <div className="cover-picker-grid">
          {pictures.map(({ id, digest, name, media_type }) => (
            <button
              className="cover-option"
              key={id}
              type="button"
              aria-pressed={id === covers[slot]?.id}
              onClick={() => choose(id)}
            >
              <LibraryCover picture={{ id, digest, media_type }} size={640} alt={nameOf({ id, name })} loading="lazy" />
            </button>
          ))}
          <button className="cover-option cover-option-reset" type="button" onClick={() => change([], '已恢复默认封面')}>
            恢复默认
          </button>
        </div>
      </div>
    </Dialog>
  );
}
