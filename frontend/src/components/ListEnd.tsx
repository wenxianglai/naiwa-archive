// 列表的结尾：快滚动到底时接着取下一页，没有取到时可以再试
import type { ReactNode } from 'react';
import { useEffect, useRef } from 'react';
import type { ShownPictures } from '../data/pictures';
import { LoadingStatus } from './Skeleton';

interface ListEndProps {
  readonly list: Pick<ShownPictures, 'pictures' | 'hasMore' | 'status' | 'loadMore' | 'retry'> & {
    readonly source: { readonly key: string };
  };
  /** 搜索或筛选时，标题处已经提示正在等待 */
  readonly waitingInHeading?: boolean;
  /** 全部取到以后显示的内容 */
  readonly children?: ReactNode;
}

export function ListEnd({ list, waitingInHeading, children }: ListEndProps) {
  const { pictures, hasMore, status, loadMore, retry } = list;
  const markRef = useRef<HTMLParagraphElement | null>(null);

  // 离底部还有一屏半就开始取，手机上慢慢往下滑时不用等。
  // 观察者只在进入和离开时说一声，所以每取到一页就换一个新的，它会马上再看一次
  useEffect(() => {
    const mark = markRef.current;
    if (!mark || !hasMore || status !== 'ready') return;
    const observer = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) loadMore();
      },
      { rootMargin: '0px 0px 150%' },
    );
    observer.observe(mark);
    return () => observer.disconnect();
  }, [hasMore, status, pictures.length, list.source.key]);

  if (status === 'failed') {
    return (
      <div className="list-end body-md notice-enter" role="alert">
        <p>{pictures.length > 0 ? '有的图片没有加载出来' : '图片没有加载出来'}</p>
        <button className="button label-lg" type="button" onClick={retry}>
          再试一次
        </button>
      </div>
    );
  }
  if (waitingInHeading) return null;
  if (status === 'loading' && pictures.length === 0) return <LoadingStatus />;
  if (hasMore) {
    return (
      <p ref={markRef} className="list-end body-md" role="status">
        {status === 'loading' && (
          <span className="loading-label">
            <span aria-hidden="true" className="loading-mark" />
            正在加载…
          </span>
        )}
      </p>
    );
  }
  return children;
}
