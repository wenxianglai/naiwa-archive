import { useEffect } from 'react';
import { useNavigationType } from 'react-router-dom';
import type { Categories, Category } from '../../naiwa';
import { api } from './api';
import { pictureClock, usePicturesReadAfter } from './pictures';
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
let coversAt = 0;

function loadNames(): Promise<void> {
  const since = pictureClock();
  loadingNames ??= api.categories()
    .then((categories) => {
      coversAt = since;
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
  const newer = usePicturesReadAfter(coversAt);

  // 返回时分类的名称和顺序不变。若详情或列表已经发现换图，封面和 GIF 标识必须一起更新。
  function updateCovers(category: Category): Category {
    const records = category.covers.map(newer).filter(record => record !== undefined);
    if (!records.length) return category;
    const gifs = new Set(category.gif_ids);
    const revisions = { ...category.cover_revisions };
    for (const { id, media_type, media_revision } of records) {
      if (media_type === 'gif') gifs.add(id);
      else gifs.delete(id);
      if (media_revision) revisions[id] = media_revision;
      else delete revisions[id];
    }
    return { ...category, gif_ids: [...gifs], cover_revisions: revisions };
  }

  return {
    topics: tags.slice(0, MOST_TOPICS).map(updateCovers),
    collections: series.map(updateCovers),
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
