// 新建合集或标签时，在表单下面选封面。
import type { Kind, Picture } from '../../data/api';
import { LibraryCover } from '../../components/LibraryCover';
import { COVER_COUNT } from '../../data/covers';
import { nameOf } from '../../format';

const HINT = { series: `点选最多 ${COVER_COUNT.series} 张作为封面`, tag: '点选 1 张作为趋势封面' };

interface CoverCandidatesProps {
  readonly kind: Kind;
  readonly pictures: readonly Picture[];
  /** 选好的图片的编号，先选的在前面 */
  readonly chosen: readonly number[];
  readonly onChoose: (chosen: readonly number[]) => void;
}

export function CoverCandidates({ kind, pictures, chosen, onChoose }: CoverCandidatesProps) {
  const most = COVER_COUNT[kind];

  /** 再按一次就不要了。已经选满时，换掉最早选的 */
  function toggle(id: number) {
    onChoose(chosen.includes(id) ? chosen.filter((other) => other !== id) : [...chosen, id].slice(-most));
  }

  return (
    <section className="inline-gallery" aria-labelledby="gallery-title">
      <div className="head">
        <h2 className="title" id="gallery-title">
          候选图片（{chosen.length > 0 ? `已选 ${chosen.length} / ${most} 张封面` : HINT[kind]}）
        </h2>
      </div>
      <div className="gallery-grid">
        {pictures.map(({ id, digest, name, media_type }) => (
          <button
            className="gallery-card gallery-pick"
            key={id}
            type="button"
            aria-pressed={chosen.includes(id)}
            onClick={() => toggle(id)}
          >
            <LibraryCover picture={{ id, digest, media_type }} size={640} alt={nameOf({ id, name })} loading="lazy" />
          </button>
        ))}
      </div>
    </section>
  );
}
