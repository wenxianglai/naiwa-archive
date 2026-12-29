// 分类：标签就是分类页“趋势”里的话题，系列就是“分类合集”。名字和张数来自接口的 /tags 和 /series。
// 接口里没有封面，所以用每个分类里点赞最多的图片
import { useEffect, useState } from 'react';
import { useNavigationType } from 'react-router-dom';
import type { Facets, Meme, Search } from '../../naiwa';
import { api } from './api';
import { createStore, keepOverReload, type Store } from './store';

export interface Names {
  /** 图片多的在前 */
  readonly tags: Facets['data'];
  readonly series: Facets['data'];
  readonly status: 'loading' | 'ready' | 'failed';
}

export interface Category {
  readonly name: string;
  /** 有多少张图片 */
  readonly count: number;
  /** 封面图片的编号。还没有取到时是空的 */
  readonly covers: readonly number[];
}

// 标签可能有几百个，分类页只放图片最多的这些，其他的可以搜索
const MOST_TOPICS = 40;
const COLLECTION_COVERS = 3;
const ASKED_TOGETHER = 4; // 一次问几个分类的封面。问得太多，图片就要排在它们后面

const names: Store<Names> = createStore(
  keepOverReload<Names>('naiwa-names', (last) => (names.get().status === 'ready' ? names.get() : (last ?? names.get()))) ?? {
    tags: [],
    series: [],
    status: 'loading',
  },
);
/** 每个分类的封面。key 是 'tag 经典' 或者 'series 经典原图' */
type Covers = ReadonlyMap<string, readonly number[]>;
const covers: Store<Covers> = createStore<Covers>(
  new Map(
    keepOverReload<[string, readonly number[]][]>('naiwa-covers', (last) => [...new Map([...(last ?? []), ...covers.get()])]),
  ),
);

let isFresh = false; // 打开网站以后问过没有。刷新时先显示存下来的，再问一次
let loadingNames: Promise<void> | null = null;

function loadNames(): Promise<void> {
  loadingNames ??= Promise.all([api.tags(), api.series()])
    .then(([tags, series]) => {
      isFresh = true;
      names.set({ tags: tags.data, series: series.data, status: 'ready' });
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

let loadingCovers: Promise<void> | null = null;

function loadCovers(): Promise<void> {
  loadingCovers ??= findCovers()
    .catch(() => {}) // 没有封面也能选，下次来再取
    .finally(() => {
      loadingCovers = null;
    });
  return loadingCovers;
}

async function findCovers(): Promise<void> {
  // 先在点赞最多的 50 张里找，大部分分类都找得到，不用每个分类问一次
  const [popular] = await Promise.all([api.list({ sort: 'likes', limit: 50 }), loadNames()]);
  const { tags, series } = names.get();
  const wanted: { key: string; size: number; search: Search; isIn: (meme: Meme) => boolean }[] = [
    ...tags.slice(0, MOST_TOPICS).map(({ name }) => ({
      key: `tag ${name}`,
      size: 1,
      search: { tag: [name] },
      isIn: (meme: Meme) => meme.tag.includes(name),
    })),
    ...series.map(({ name, count }) => ({
      key: `series ${name}`,
      size: Math.min(COLLECTION_COVERS, count),
      search: { series: name },
      isIn: (meme: Meme) => meme.series === name,
    })),
  ];

  const used = new Set<number>(); // 一张图片常常有几个标签，尽量不让几个话题用同一张
  const found = new Map<string, number[]>();
  for (const { key, size, isIn } of wanted) {
    const ids = popular.data.filter(isIn).map((meme) => meme.id);
    const chosen = size === 1 ? [ids.find((id) => !used.has(id)) ?? ids[0]].filter(Boolean) : ids.slice(0, size);
    if (chosen.length < size) continue;
    found.set(key, chosen);
    if (size === 1) used.add(chosen[0]);
  }
  covers.set(new Map([...covers.get(), ...found]));

  const missing = wanted.filter(({ key }) => !found.has(key));
  while (missing.length > 0) {
    const others = await Promise.all(
      missing.splice(0, ASKED_TOGETHER).map(async ({ key, size, search }): Promise<[string, number[]]> => {
        const page = await api.list({ ...search, sort: 'likes', limit: size });
        return [key, page.data.map((meme) => meme.id)];
      }),
    );
    covers.set(new Map([...covers.get(), ...others]));
  }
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
  const known = covers.use();
  const navigationType = useNavigationType();

  useEffect(() => {
    if (navigationType === 'PUSH' || known.size === 0) void loadCovers();
  }, []);

  const describe = (kind: string, facets: Facets['data']): Category[] =>
    facets.map(({ name, count }) => ({ name, count, covers: known.get(`${kind} ${name}`) ?? [] }));
  return {
    topics: describe('tag', tags.slice(0, MOST_TOPICS)),
    collections: describe('series', series),
    status,
    retry: () => void loadCovers(),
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
