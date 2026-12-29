import type { ReactElement, ReactNode } from 'react';
import { createContext, useContext, useEffect, useEffectEvent, useLayoutEffect, useState } from 'react';
import { useLocation, useNavigationType } from 'react-router-dom';
import { enterPage } from '../../components/pageMotion';
import { readStatus } from '../data/status';
import { PageSkeleton, type SkeletonPage } from './PageSkeleton';

export const PageDirection = createContext(0);
const positions = new Map<string, number>();

interface PageDataProps<Data> {
  /** 整页用页面名称，局部刷新时复用当前页的工具栏。 */
  readonly skeleton: SkeletonPage | ReactElement;
  /** 打开页面时读，重试时再读一次 */
  readonly read: () => Promise<Data>;
  readonly children: (data: Data) => ReactNode;
}

/** 读到数据以后才显示页面。读不到时说明原因，可以重试 */
export function PageData<Data>({ read, children, skeleton }: PageDataProps<Data>) {
  const [result, setResult] = useState<{ data: Data } | { problem: string } | null>(null);
  const [round, setRound] = useState(1);
  const readNow = useEffectEvent(read);
  const direction = useContext(PageDirection);
  const { key } = useLocation();
  const navigation = useNavigationType();

  // 返回时浏览器先看到很短的加载提示。等列表就绪再恢复这一条访问记录的位置。
  useLayoutEffect(() => {
    if (!result || !('data' in result)) return;
    const top = positions.get(key);
    if (navigation === 'POP' && top !== undefined) window.scrollTo({ top, behavior: 'instant' });
    return () => {
      positions.delete(key);
      positions.set(key, window.scrollY);
      if (positions.size > 50) positions.delete(positions.keys().next().value!);
    };
  }, [key, navigation, result]);

  // 等正文挂载后再播放。加载提示、重试和页内筛选不参与换页。
  useLayoutEffect(() => {
    if (round !== 1 || !result || !('data' in result)) return;
    return enterPage(direction, 'main.page > :is(section, .scroll, .avatar-grid, .cols, .two, .halves, .desk, .split)');
  }, [direction, result, round]);

  useEffect(() => {
    let isOver = false;
    function finish(next: { data: Data } | { problem: string }) {
      if (!isOver) setResult(next);
    }
    readNow().then(
      (data) => finish({ data }),
      (error: Error) => finish({ problem: error.message }),
    );
    readStatus().catch(() => {}); // 连不上时，上面会告诉用户
    return () => {
      isOver = true;
    };
  }, [round]);

  function retry() {
    setResult(null);
    setRound(round + 1);
  }

  if (result && 'data' in result) return children(result.data);
  if (result) {
    return (
      <div className="page">
        <section className="empty notice-enter" key={round} id="load-problem" role="alert">
          <h1 className="title-large">没有读到图库</h1>
          <p>{result.problem}</p>
          <button className="button button-small" type="button" onClick={retry}>
            重试
          </button>
        </section>
      </div>
    );
  }
  return typeof skeleton === 'string' ? <PageSkeleton page={skeleton} /> : skeleton;
}
