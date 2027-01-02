import { useEffect, useEffectEvent, useState } from 'react';
import { useNavigationType } from 'react-router-dom';
import { ApiError } from '../../naiwa';
import { api } from './api';
import type { ShownPictures } from './pictures';

export type Neighbors = ReadonlyMap<number, ReadonlySet<number>>;

const data = import.meta.env.VITE_NAIWA_DATA;
const mode = import.meta.env.MODE;
const enabled = data !== 'mock' && data !== 'demo' && mode !== 'mock' && mode !== 'demo';

interface Index {
  pairs: Neighbors;
  ready?: ReadonlySet<number>;
}

let previous: Index | null = null;

function isGif(item: ShownPictures['pictures'][number]) {
  return item.record?.media_type === 'gif';
}

/** 首屏可先排已核对的连续图片。后续只追加整页，不跨过缺失的编号。 */
export function readyPages(list: ShownPictures, ready?: ReadonlySet<number>): ShownPictures {
  if (!ready) return list;
  const pending = list.pictures.findIndex(item => !isGif(item) && !ready.has(item.id));
  if (pending < 0) return list;
  let count = pending - pending % list.source.first;
  if (pending < list.source.first) {
    // 进度只含静态图。已换成 GIF 的旧编号也不算缺口。
    const accounted = list.pictures.filter((item, i) => (i < pending || isGif(item)) && ready.has(item.id));
    if (accounted.length === ready.size) count = pending;
  }
  return { ...list, pictures: list.pictures.slice(0, count), status: 'loading', hasMore: true };
}

/** null 表示等待首次排版，undefined 表示沿用接口顺序。 */
export function useExploreNeighbors(explore: boolean, pictures: ShownPictures['pictures'], pageSize: number) {
  const navigation = useNavigationType();
  const active = enabled && explore;
  const [index, setIndex] = useState(() => active && navigation === 'POP' ? previous : null);
  const needsMore = useEffectEvent((ready: ReadonlySet<number>) =>
    pictures.some(item => !isGif(item) && !ready.has(item.id)));
  useEffect(() => {
    if (!active) {
      setIndex(null);
      return;
    }
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let verified: ReadonlySet<number> | undefined;
    async function load() {
      if (cancelled) return;
      // 访客还没翻到下一页时，无需反复下载整个相似表。
      if (verified && !needsMore(verified)) {
        timer = setTimeout(load, 3000);
        return;
      }
      const data = await api.exploreNeighbors().catch(error =>
        error instanceof ApiError && error.status === 404 ? { pairs: {}, total: 0, matched: 0, ready_ids: null } : null);
      if (cancelled) return;
      if (!data) {
        timer = setTimeout(load, 3000);
        return;
      }
      verified = data.ready_ids ? new Set(data.ready_ids) : undefined;
      previous = {
        pairs: new Map(Object.entries(data.pairs).map(([id, ids]) => [Number(id), new Set(ids)])),
        ready: verified,
      };
      setIndex(previous);
      if (verified) timer = setTimeout(load, verified.size < pageSize ? 750 : 3000);
      else if (data.total > 0 && data.matched === 0) timer = setTimeout(load, 30_000);
    }
    queueMicrotask(load);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [active, pageSize]);
  return active ? index : undefined;
}
