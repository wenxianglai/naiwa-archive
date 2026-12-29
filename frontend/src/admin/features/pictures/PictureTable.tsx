import type { ChangeEvent } from 'react';
import { useLayoutEffect, useRef } from 'react';
import { Icon } from '../../../components/Icon';
import type { Picture } from '../../data/api';
import { imageOf } from '../../data/api';
import { codeOf, count, dateOf, nameOf } from '../../format';
import type { Sort } from './filter';

interface PictureTableProps {
  /** 画面上的这几行 */
  readonly rows: readonly Picture[];
  readonly sort: Sort;
  readonly selected: ReadonlySet<number>;
  readonly onSort: (sort: Sort) => void;
  readonly onSelect: (ids: readonly number[], isSelected: boolean) => void;
  readonly onOpen: (id: number) => void;
}

export function PictureTable({ rows, sort, selected, onSort, onSelect, onOpen }: PictureTableProps) {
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
    <div className="scroll" id="found">
      <table className="table pictures">
        <thead>
          <tr>
            <th scope="col">
              <PickAll ids={ids} selected={selected} onSelect={onSelect} />
            </th>
            <th scope="col">图片</th>
            <th scope="col">合集</th>
            <SortHead name="点赞" field="likes" sort={sort} onSort={onSort} />
            <SortHead name="收录时间" field="date" sort={sort} onSort={onSort} />
            <th scope="col">状态</th>
          </tr>
        </thead>
        <tbody id="rows">
          {rows.map((picture) => {
            const { id, digest, name, tag, series, likes, created_at, deleted } = picture;
            const author = picture.contributor_id && `投稿人 ${picture.contributor_name ?? ''} #${picture.contributor_id}`;
            const note = [name && codeOf(id), author, tag.join('、')].filter(Boolean).join(' · ');
            return (
              <tr key={id} data-id={id} data-deleted={deleted}>
                <td>
                  <label className="hit">
                    <input
                      type="checkbox"
                      aria-label={`选择 ${codeOf(id)}`}
                      checked={selected.has(id)}
                      onChange={(event) => handlePick(id, event)}
                    />
                  </label>
                </td>
                <th scope="row">
                  <button className="row-button" type="button" onClick={() => onOpen(id)}>
                    <img src={imageOf(id, 320, digest)} alt="" loading="lazy" />
                    <span>
                      <b>{nameOf(picture)}</b>
                      {note && <small>{note}</small>}
                    </span>
                  </button>
                </th>
                <td className={series === null ? 'muted' : undefined}>{series ?? '没有合集'}</td>
                <td className="number">{count(likes)}</td>
                <td className="number muted">{dateOf(created_at)}</td>
                <td className={deleted ? 'muted' : undefined}>{deleted ? '已下架' : '展示中'}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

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
    </label>
  );
}

interface SortHeadProps {
  readonly name: string;
  readonly field: Sort['key'];
  readonly sort: Sort;
  readonly onSort: (sort: Sort) => void;
}

function SortHead({ name, field, sort, onSort }: SortHeadProps) {
  const isSorted = sort.key === field;

  function handleClick() {
    onSort({ key: field, direction: isSorted && sort.direction === -1 ? 1 : -1 });
  }

  return (
    <th scope="col" aria-sort={!isSorted ? 'none' : sort.direction === 1 ? 'ascending' : 'descending'}>
      <button className="sort" type="button" id={`sort-${field}`} onClick={handleClick}>
        {name}
        <Icon name="chevron-down" />
      </button>
    </th>
  );
}
