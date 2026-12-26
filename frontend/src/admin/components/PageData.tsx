import type { ReactNode } from 'react';
import { useEffect, useEffectEvent, useState } from 'react';
import { readWaiting } from '../data/waiting';

interface PageDataProps<Data> {
  /** 打开页面时读，重试时再读一次 */
  readonly read: () => Promise<Data>;
  readonly children: (data: Data) => ReactNode;
}

/** 读到数据以后才显示页面。读不到时说明原因，可以重试 */
export function PageData<Data>({ read, children }: PageDataProps<Data>) {
  const [result, setResult] = useState<{ data: Data } | { problem: string } | null>(null);
  const [isSlow, setIsSlow] = useState(false);
  const [round, setRound] = useState(1);
  const readNow = useEffectEvent(read);

  useEffect(() => {
    let isOver = false;
    // 等审核的图片有几百张时，后台启动后的第一次要读几秒
    const timer = window.setTimeout(() => setIsSlow(true), 500);
    function finish(next: { data: Data } | { problem: string }) {
      window.clearTimeout(timer);
      if (!isOver) setResult(next);
    }
    readNow().then(
      (data) => finish({ data }),
      (error: Error) => finish({ problem: error.message }),
    );
    readWaiting().catch(() => {}); // 连不上时，上面会告诉用户
    return () => {
      isOver = true;
      window.clearTimeout(timer);
    };
  }, [round]);

  function retry() {
    setResult(null);
    setIsSlow(false);
    setRound(round + 1);
  }

  if (result && 'data' in result) return children(result.data);
  if (result) {
    return (
      <div className="page">
        <section className="empty" id="load-problem" role="alert">
          <h1 className="title-large">没有读到图库</h1>
          <p>{result.problem}</p>
          <button className="button button-small" type="button" onClick={retry}>
            重试
          </button>
        </section>
      </div>
    );
  }
  return isSlow ? (
    <div className="page">
      <section className="empty" role="status">
        <p>正在读图库…</p>
      </section>
    </div>
  ) : null;
}
