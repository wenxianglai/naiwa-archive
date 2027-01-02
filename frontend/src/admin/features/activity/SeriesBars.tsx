// 喜欢的合集：点赞、评论、收藏和投稿最多的六个合集。图片是合集里最受欢迎的那一张。
import { LibraryCover } from '../../components/LibraryCover';
import { pictures } from '../../data/library';
import { count } from '../../format';
import type { DayAction } from './activity';

export function SeriesBars({ actions }: { actions: readonly DayAction[] }) {
  const seriesOf = new Map(pictures.get().map((picture) => [picture.id, picture.series]));
  const series = new Map<string, Map<number, number>>(); // 合集 → 图片 → 几次
  for (const { picture } of actions) {
    const name = seriesOf.get(picture) ?? '没有合集';
    const times = series.get(name) ?? new Map<number, number>();
    series.set(name, times.set(picture, (times.get(picture) ?? 0) + 1));
  }
  const rows = [...series]
    .map(([name, times]) => {
      const [[favourite]] = [...times].sort(([idA, a], [idB, b]) => b - a || idA - idB);
      return { name, favourite, total: [...times.values()].reduce((sum, value) => sum + value, 0) };
    })
    .sort((a, b) => b.total - a.total)
    .slice(0, 6);

  return (
    <section>
      <div className="head">
        <h2 className="title">喜欢的合集</h2>
      </div>
      <ul className="series">
        {rows.map(({ name, favourite, total }) => (
          <li key={name}>
            <LibraryCover picture={favourite} alt="" />
            <span className="series-name">{name}</span>
            <span className="series-bar">
              <i style={{ width: `${(total / rows[0].total) * 84}%` }} />
              {count(total)}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
