// 相关奶蛙：每张推荐的图片上面叠着它和左边那张有什么一样。按合集和标签找的，叠得越高，排得越前。
import { LibraryCover } from '../../components/LibraryCover';
import { nameOf, shortCount } from '../../format';
import type { Related } from './algorithms';

interface RelatedChartProps {
  readonly related: Related;
  readonly onChoose: (id: number) => void;
}

export function RelatedChart({ related: { source, found }, onChoose }: RelatedChartProps) {
  return (
    <>
      <div className="legend">
        <span data-block="series">同合集</span>
        <span data-block="tag">相同标签</span>
        <span>♡ 点赞</span>
      </div>
      <div className="related">
        <div className="source">
          <LibraryCover picture={source.id} alt="" />
          <p>{nameOf(source)}</p>
          <small>{[source.series, ...source.tag].filter(Boolean).join(' · ') || '没有合集和标签'}</small>
        </div>
        {found.length === 0 && <p className="muted">没有同合集或者相同标签的图片</p>}
        <div className="stacks">
          {found.map(({ id, name, likes, isSameSeries, common }) => (
            <div key={id}>
              {Array.from({ length: common }, (_, index) => (
                <i key={index} data-block="tag" />
              ))}
              {isSameSeries && <i data-block="series" />}
              <button
                type="button"
                aria-label={`${nameOf({ id, name })}，${isSameSeries ? '同合集，' : ''}${common} 个相同标签，看它的相关奶蛙`}
                onClick={() => onChoose(id)}
              >
                <LibraryCover picture={id} alt="" />
              </button>
              <p>♡ {shortCount(likes)}</p>
            </div>
          ))}
        </div>
      </div>
    </>
  );
}
