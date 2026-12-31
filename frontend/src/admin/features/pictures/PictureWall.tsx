import type { ChangeEvent } from 'react';
import { useLayoutEffect, useRef } from 'react';
import { Icon } from '../../../components/Icon';
import type { Picture } from '../../data/api';
import { imageOf } from '../../data/api';
import { codeOf, count, dateOf, nameOf } from '../../format';
import type { Sort } from './filter';

interface PictureWallProps {
  readonly current: number | undefined;
  readonly rows: readonly Picture[];
  readonly sort: Sort;
  readonly selected: ReadonlySet<number>;
  readonly onSort: (sort: Sort) => void;
  readonly onSelect: (ids: readonly number[], isSelected: boolean) => void;
  readonly onOpen: (id: number) => void;
}

export function PictureWall({ current, rows, sort, selected, onSort, onSelect, onOpen }: PictureWallProps) {
  const lastPickedRef = useRef<number>(undefined);
  const ids = rows.map(({ id }) => id);

  /** 按住 Shift 再勾一张时，它和上一次勾的，还有中间的都一起勾 */
  function handlePick(id: number, event: ChangeEvent<HTMLInputElement>) {
    const { shiftKey } = event.nativeEvent as MouseEvent; // 勾选框的 change 是从 click 来的
    const from = lastPickedRef.current === undefined ? -1 : ids.indexOf(lastPickedRef.current);
    const to = ids.indexOf(id);
    const isRange = shiftKey && from !== -1;
    onSelect(isRange ? ids.slice(Math.min(from, to), Math.max(from, to) + 1) : [id], event.target.checked);
    lastPickedRef.current = id;
  }

  return (
    <section className="picture-wall" id="found" aria-label="图片列表">
      <div className="wall-bar">
        <PickAll ids={ids} selected={selected} onSelect={onSelect} />
        <select
          aria-label="图片排序"
          value={SORTS.findIndex(({ key, direction }) => key === sort.key && direction === sort.direction)}
          onChange={(event) => onSort(SORTS[event.target.selectedIndex]!)}
        >
          {SORTS.map(({ label }, index) => <option key={label} value={index}>{label}</option>)}
        </select>
      </div>
      <ul id="rows">
        {rows.map((picture) => {
          const { id, digest, tag, series, likes, created_at, deleted } = picture;
          const author = picture.contributor_id && `投稿人 ${picture.contributor_name ?? ''} #${picture.contributor_id}`;
          const note = [codeOf(id), series, author, tag.join('、'), dateOf(created_at)].filter(Boolean).join(' · ');
          return (
            <li key={id} data-id={id} data-deleted={deleted}>
              <button
                className="row-button"
                type="button"
                title={note}
                aria-pressed={current === id}
                onClick={() => onOpen(id)}
              >
                <span className="wall-photo">
                  <img src={imageOf(id, 320, digest)} alt="" loading="lazy" />
                  {deleted && <span className="off">已下架</span>}
                  <span className="likes"><Icon name="heart" />{count(likes)}</span>
                </span>
                <b>{nameOf(picture)}</b>
              </button>
              <label className="hit">
                <input
                  type="checkbox"
                  aria-label={`选择 ${codeOf(id)}`}
                  checked={selected.has(id)}
                  onChange={(event) => handlePick(id, event)}
                />
              </label>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

const SORTS: readonly (Sort & { label: string })[] = [
  { label: '点赞最多', key: 'likes', direction: -1 },
  { label: '点赞最少', key: 'likes', direction: 1 },
  { label: '最新收录', key: 'date', direction: -1 },
  { label: '最早收录', key: 'date', direction: 1 },
  { label: '按名称', key: 'name', direction: 1 },
];

interface PickAllProps {
  readonly ids: readonly number[];
  readonly selected: ReadonlySet<number>;
  readonly onSelect: (ids: readonly number[], isSelected: boolean) => void;
}

/** 只看画面上的这几行 */
function PickAll({ ids, selected, onSelect }: PickAllProps) {
  const boxRef = useRef<HTMLInputElement>(null);
  const number = ids.filter((id) => selected.has(id)).length;
  const isPartial = number > 0 && number < ids.length;

  useLayoutEffect(() => {
    boxRef.current!.indeterminate = isPartial;
  }, [isPartial]);

  return (
    <label className="hit">
      <input
        ref={boxRef}
        type="checkbox"
        id="pick-all"
        aria-label="全选"
        checked={number > 0 && number === ids.length}
        onChange={(event) => onSelect(ids, event.target.checked)}
      />
      全选
    </label>
  );
}
