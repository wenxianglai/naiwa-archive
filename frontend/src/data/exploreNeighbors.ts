import { useEffect, useState } from 'react';
import { useNavigationType } from 'react-router-dom';
import { api } from './api';

export type Neighbors = ReadonlyMap<number, ReadonlySet<number>>;

const data = import.meta.env.VITE_NAIWA_DATA;
const mode = import.meta.env.MODE;
const enabled = data !== 'mock' && data !== 'demo' && mode !== 'mock' && mode !== 'demo';

let previous: Neighbors | null = null;
async function load(): Promise<Neighbors> {
  const { pairs } = await api.exploreNeighbors();
  return new Map(Object.entries(pairs).map(([id, ids]) => [Number(id), new Set(ids)]));
}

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
    queueMicrotask(async () => {
      if (cancelled) return;
      const pairs = await load().catch(() => new Map<number, ReadonlySet<number>>());
      if (cancelled) return;
      previous = pairs;
      setIndex(pairs);
    });
    return () => { cancelled = true; };
  }, [active]);
  return active ? index : undefined;
}
