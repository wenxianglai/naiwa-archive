import { useEffect } from 'react';
import { createStore } from './store';

type Pairs = Record<string, number[]>;
export type Neighbors = ReadonlyMap<number, ReadonlySet<number>>;

// 只在真实图库打开无搜索词的探索页时，才加载本地生成的编号表。
const files = import.meta.glob<Pairs>('./explore-neighbors.generated.json', { import: 'default' });
const load = files['./explore-neighbors.generated.json'];
const data = import.meta.env.VITE_NAIWA_DATA;
const mode = import.meta.env.MODE;
const enabled = !!load && data !== 'mock' && data !== 'demo' && mode !== 'mock' && mode !== 'demo';
const index = createStore<Neighbors | null>(null);
let loading = false;

/** null 表示等待首次排版，undefined 表示沿用接口顺序。 */
export function useExploreNeighbors(explore: boolean) {
  const current = index.use();
  useEffect(() => {
    if (!explore || !enabled || loading || current) return;
    loading = true;
    load().then(pairs => {
      index.set(new Map(Object.entries(pairs).map(([id, ids]) => [Number(id), new Set(ids)])));
    }).catch(() => index.set(new Map()));
  }, [explore, current]);
  return explore && enabled ? current : undefined;
}
