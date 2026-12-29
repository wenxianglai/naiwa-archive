import { useEffect, useState } from 'react';
import { useNavigationType } from 'react-router-dom';
import { api } from './api';

export type Neighbors = ReadonlyMap<number, ReadonlySet<number>>;

const data = import.meta.env.VITE_NAIWA_DATA;
const mode = import.meta.env.MODE;
const enabled = data !== 'mock' && data !== 'demo' && mode !== 'mock' && mode !== 'demo';

let previous: Neighbors | null = null;
const RECHECK_MS = 30_000;

/** null 表示等待首次排版，undefined 表示沿用接口顺序。 */
export function useExploreNeighbors(explore: boolean) {
  const navigation = useNavigationType();
  const active = enabled && explore;
  const [index, setIndex] = useState(() => active && navigation === 'POP' ? previous : null);
  useEffect(() => {
    if (!active) {
      setIndex(null);
      return;
    }
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    async function load() {
      if (cancelled) return;
      const data = await api.exploreNeighbors().catch(() => null);
      if (cancelled) return;
      const waiting = data ? data.total > 0 && data.matched === 0 : timer !== undefined;
      // 首次先用预览图排版。重建期间不重复换位，拿到模型特征后再更新。
      if (timer === undefined || !waiting) {
        previous = new Map(Object.entries(data?.pairs ?? {}).map(([id, ids]) => [Number(id), new Set(ids)]));
        setIndex(previous);
      }
      if (waiting) timer = setTimeout(load, RECHECK_MS);
    }
    queueMicrotask(load);
    return () => {
      cancelled = true;
      clearTimeout(timer);
    };
  }, [active]);
  return active ? index : undefined;
}
