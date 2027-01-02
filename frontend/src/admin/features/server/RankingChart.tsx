// 排行：点赞最多的十张。
import { LibraryCover } from '../../components/LibraryCover';
import type { Picture } from '../../data/api';
import { nameOf, shortCount } from '../../format';

interface RankingChartProps {
  readonly ranking: readonly Picture[];
  readonly onChoose: (id: number) => void;
}

export function RankingChart({ ranking, onChoose }: RankingChartProps) {
  const top = Math.max(1, ...ranking.map(({ likes }) => likes));
  const isTied = ({ likes }: Picture) => ranking.filter((picture) => picture.likes === likes).length > 1;

  return (
    <>
      <div className="legend">
        <span data-block="likes">点赞</span>
        {ranking.some(isTied) && <span data-block="tag">同票，新的在前</span>}
      </div>
      <div className="stacks">
        {ranking.map((picture) => (
          <div key={picture.id}>
            <i
              data-block={isTied(picture) ? 'tag' : 'likes'}
              style={{ height: Math.max(4, (picture.likes / top) * 150) }}
            />
            <button
              type="button"
              aria-label={`${nameOf(picture)}，${picture.likes} 个赞，看它的相关奶蛙`}
              onClick={() => onChoose(picture.id)}
            >
              <LibraryCover picture={picture.id} alt="" />
            </button>
            <p>{shortCount(picture.likes)}</p>
          </div>
        ))}
      </div>
    </>
  );
}
