// 搜索：每加一个条件还剩几张，下面是最新的 60 张，不符合条件的变淡。
import { LibraryCover } from '../../components/LibraryCover';
import { count, nameOf } from '../../format';
import type { Filter, Searched } from './algorithms';

/** 图片最多的几个名字 */
export function commonNames(names: readonly (string | null)[], most: number): readonly string[] {
  const counts = new Map<string, number>();
  for (const name of names) {
    if (name !== null) counts.set(name, (counts.get(name) ?? 0) + 1);
  }
  return [...counts]
    .sort(([, a], [, b]) => b - a)
    .slice(0, most)
    .map(([name]) => name);
}

interface SearchFormProps {
  readonly filter: Filter;
  /** 图片最多的几个合集和标签 */
  readonly series: readonly string[];
  readonly tags: readonly string[];
  readonly onChange: (filter: Filter) => void;
}

/** 再按一次选着的，就是不要这个条件 */
export function SearchForm({ filter, series, tags, onChange }: SearchFormProps) {
  return (
    <div className="filters">
      <div className="search">
        <input
          type="search"
          aria-label="关键词"
          placeholder="名称、编号、标签或合集"
          maxLength={80}
          value={filter.text}
          onChange={(event) => onChange({ ...filter, text: event.target.value })}
        />
      </div>
      <div className="row" role="group" aria-label="合集">
        {series.map((name) => (
          <button
            key={name}
            className="option"
            type="button"
            aria-pressed={name === filter.series}
            onClick={() => onChange({ ...filter, series: name === filter.series ? null : name })}
          >
            {name}
          </button>
        ))}
      </div>
      <div className="row" role="group" aria-label="标签">
        {tags.map((name) => (
          <button
            key={name}
            className="option"
            type="button"
            aria-pressed={name === filter.tag}
            onClick={() => onChange({ ...filter, tag: name === filter.tag ? null : name })}
          >
            {name}
          </button>
        ))}
      </div>
    </div>
  );
}

export function SearchFunnel({ searched: { online, steps, matching } }: { searched: Searched }) {
  return (
    <>
      <ul className="funnel">
        {steps.map(({ name, left }) => (
          <li key={name}>
            <span>{name}</span>
            <span className="bar">
              <i style={{ width: `${(left / online.length) * 90}%` }} />
              {count(left)}
            </span>
          </li>
        ))}
      </ul>
      <div className="wall">
        {online.slice(0, 60).map((picture) => (
          <LibraryCover
            key={picture.id}
            picture={picture.id}
            alt=""
            title={nameOf(picture)}
            data-matching={matching.has(picture.id)}
          />
        ))}
      </div>
    </>
  );
}
