import { useEffect, useState } from 'react';
import { useNavigationType } from 'react-router-dom';
import type { Categories, Category } from '../../naiwa';
import { api } from './api';
import { createStore, keepOverReload, type Store } from './store';

export type { Category } from '../../naiwa';

export interface Names extends Categories {
  readonly status: 'loading' | 'ready' | 'failed';
}

// 标签可能有几百个，分类页只放图片最多的这些，其他的可以搜索
const MOST_TOPICS = 40;

const names: Store<Names> = createStore(
  keepOverReload<Names>('naiwa-categories', (last) => (names.get().status === 'ready' ? names.get() : (last ?? names.get()))) ?? {
    tags: [],
    series: [],
    status: 'loading',
  },
);

let isFresh = false; // 打开网站以后问过没有。刷新时先显示存下来的，再问一次
let loadingNames: Promise<void> | null = null;

function loadNames(): Promise<void> {
  loadingNames ??= api.categories()
    .then((categories) => {
      isFresh = true;
      names.set({ ...categories, status: 'ready' });
    })
    .catch(() => {
      // 已经有名字时，留着原来的
      if (names.get().status !== 'ready') names.set({ ...names.get(), status: 'failed' });
    })
    .finally(() => {
      loadingNames = null;
    });
  return loadingNames;
}

/** 所有标签和系列的名字。用不到时不去问接口 */
export function useNames(isNeeded = true): Names {
  const navigationType = useNavigationType();
  // 点链接来的，看看有没有新的。返回和前进时用原来的
  useEffect(() => {
    if (isNeeded && (navigationType === 'PUSH' || !isFresh)) void loadNames();
  }, [isNeeded]);
  return names.use();
}

/** 分类页的话题和合集，都带着封面 */
export function useCategories() {
  const { tags, series, status } = useNames();
  return {
    topics: tags.slice(0, MOST_TOPICS),
    collections: series,
    status,
    retry: () => void loadNames(),
    /** 网址里的名字能不能用。图库里没有时返回空的。还没有问到有哪些时，先相信它 */
    knownName(facets: 'tags' | 'series', name: string | null): string {
      if (!name) return '';
      const isKnown = { tags, series }[facets].some((facet) => facet.name === name);
      return isKnown || status !== 'ready' ? name : '';
    },
  };
}

export interface TagCollectionState {
  readonly items: readonly Category[];
  readonly status: 'idle' | 'loading' | 'ready' | 'failed';
  readonly retry: () => void;
}

const COLLECTION_COVERS = 3;
const ASKED_TOGETHER = 4;
const tagCollectionsCache = new Map<string, readonly Category[]>();

/** 查找包含某个标签的合集，按该标签下的图片数降序排列 */
export function useTagCollections(
  tag: string,
  collections: readonly Category[],
  enabled: boolean,
): TagCollectionState {
  const [attempt, setAttempt] = useState(0);
  const cached = tagCollectionsCache.get(tag);
  const [state, setState] = useState<{ items: readonly Category[]; status: 'idle' | 'loading' | 'ready' | 'failed' }>(() =>
    cached ? { items: cached, status: 'ready' } : { items: [], status: 'idle' },
  );

  useEffect(() => {
    if (!enabled || !tag) {
      const hit = tagCollectionsCache.get(tag);
      setState(hit ? { items: hit, status: 'ready' } : { items: [], status: 'idle' });
      return;
    }
    const hit = tagCollectionsCache.get(tag);
    if (hit) {
      setState({ items: hit, status: 'ready' });
      return;
    }
    if (collections.length === 0) {
      setState({ items: [], status: 'ready' });
      return;
    }

    let cancelled = false;
    setState({ items: [], status: 'loading' });

    async function load() {
      const queue = [...collections];
      const matches: Category[] = [];
      try {
        while (queue.length > 0) {
          const batch = queue.splice(0, ASKED_TOGETHER);
          const pages = await Promise.all(
            batch.map(async (col) => {
              const page = await api.list({ tag: [tag], series: col.name, sort: 'likes', limit: COLLECTION_COVERS });
              return { name: col.name, count: page.total, covers: page.data.map((meme) => meme.id) };
            }),
          );
          if (cancelled) return;
          for (const entry of pages) {
            if (entry.count > 0) matches.push(entry);
          }
        }
        matches.sort((a, b) => b.count - a.count || a.name.localeCompare(b.name));
        tagCollectionsCache.set(tag, matches);
        setState({ items: matches, status: 'ready' });
      } catch {
        if (!cancelled) setState({ items: [], status: 'failed' });
      }
    }

    void load();
    return () => {
      cancelled = true;
    };
  }, [tag, collections, enabled, attempt]);

  return {
    items: cached ?? state.items,
    status: cached ? 'ready' : state.status,
    retry: () => setAttempt((prev) => prev + 1),
  };
}
