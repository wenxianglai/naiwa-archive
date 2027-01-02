// 图片页上面的筛选：合集、搜索和状态。
import type { Ref } from 'react';
import { Icon } from '../../../components/Icon';
import { OptionList } from '../../../components/OptionList';
import type { Picture } from '../../data/api';
import { imageOf } from '../../data/api';
import { names, pictures } from '../../data/library';
import { count } from '../../format';
import { useMenu } from '../../hooks';
import logo from '../../images/logo.webp';
import type { Status } from './filter';
import { STATUSES } from './filter';

interface SeriesChipsProps {
  readonly series: string | null;
  readonly onChange: (series: string | null) => void;
  /** “全部图片” */
  readonly firstRef: Ref<HTMLButtonElement>;
}

export function SeriesChips({ series, onChange, firstRef }: SeriesChipsProps) {
  const all = pictures.use();
  const { series: allSeries } = names.use();
  const withoutSeries = all.filter((picture) => picture.series === null);

  const chips = [
    { value: '', name: '全部图片', cover: logo, total: all.length },
    ...allSeries.map(({ name, count: total }) => ({
      value: name,
      name,
      cover: coverOf(all.filter((picture) => picture.series === name)),
      total,
    })),
  ];

  return (
    <div className="chips" role="group" aria-label="按合集看" id="chips">
      {chips.map(({ value, name, cover, total }) => (
        <Chip
          key={value}
          ref={value === '' ? firstRef : undefined}
          name={name}
          cover={cover}
          total={total}
          isChosen={value === series}
          onClick={() => onChange(value)}
        />
      ))}
      {withoutSeries.length > 0 && (
        <Chip
          name="没有合集"
          cover={coverOf(withoutSeries)}
          total={withoutSeries.length}
          isChosen={series === null}
          onClick={() => onChange(null)}
        />
      )}
    </div>
  );
}

/** 点赞最多的那张图片，当筛选的图标用 */
function coverOf(matches: readonly Picture[]): string | null {
  if (matches.length === 0) return null;
  const best = matches.reduce((most, picture) => (picture.likes > most.likes ? picture : most));
  return imageOf(best.id, 320, best.digest);
}

interface ChipProps {
  readonly ref?: Ref<HTMLButtonElement>;
  readonly name: string;
  readonly cover: string | null;
  readonly total: number;
  readonly isChosen: boolean;
  readonly onClick: () => void;
}

function Chip({ ref, name, cover, total, isChosen, onClick }: ChipProps) {
  return (
    <button className="chip" type="button" ref={ref} aria-pressed={isChosen} onClick={onClick}>
      {cover && <img src={cover} alt="" />}
      <span>{name}<small>{count(total)}</small></span>
    </button>
  );
}

interface StatusFilterProps {
  readonly status: Status;
  readonly onChange: (status: Status) => void;
}

export function StatusTabs({ status, onChange }: StatusFilterProps) {
  const all = pictures.use();
  return (
    <div className="tabs" role="group" aria-label="图片状态">
      {STATUSES.slice(0, 3).map((option) => (
        <button type="button" key={option.value} aria-pressed={status === option} onClick={() => onChange(option)}>
          {option.value ? option.name : '全部'}
          {option.value && <span className="badge">{count(all.filter(option.isIn).length)}</span>}
        </button>
      ))}
    </div>
  );
}

export function StatusFilter({ status, onChange }: StatusFilterProps) {
  const menu = useMenu(STATUSES, onChange, STATUSES.indexOf(status));
  return (
    <div className="dropdown" id="status">
      <button
        className="intake-action dropdown-trigger"
        type="button"
        id="status-btn"
        aria-haspopup="listbox"
        aria-label={`更多筛选，当前状态：${status.name}`}
        title={`更多筛选，当前状态：${status.name}`}
        onClick={(event) => {
          event.currentTarget.focus(); // Safari 按了按钮不给焦点，那样按别的地方时选单不会收起来
          menu.setOpen(!menu.isOpen);
        }}
        onBlur={() => menu.setOpen(false)}
        onKeyDown={menu.handleKeyDown}
        {...menu.trigger}
      >
        <span className="intake-icon">
          <svg className="icon" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" aria-hidden="true">
            <path d="M3 6h18M6 12h12M9 18h6" />
          </svg>
        </span>
        <span>{STATUSES.indexOf(status) < 3 ? '更多筛选' : status.name}</span>
        <Icon name="chevron-right" />
      </button>
      <OptionList className="dropdown-menu" aria-label="状态" {...menu.list}>
        {menu.isOpen && STATUSES.map((option, index) => (
          <li key={option.value} aria-selected={option === status} {...menu.optionAt(index)}>
            {option.name}
          </li>
        ))}
      </OptionList>
    </div>
  );
}
