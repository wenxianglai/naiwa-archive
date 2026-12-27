// 页面共用的内容都放在这样的小仓库里：账号、图片、分类和评论。内容变了以后，用到它的组件会重新显示
import { useSyncExternalStore } from 'react';

export interface Store<Value> {
  readonly get: () => Value;
  /** 内容不要直接改，换成新的一份，组件才知道它变了 */
  readonly set: (next: Value) => void;
  /** 在组件里用 */
  readonly use: () => Value;
}

export function createStore<Value>(initial: Value): Store<Value> {
  let value = initial;
  const listeners = new Set<() => void>();
  const get = () => value;
  const subscribe = (listener: () => void) => {
    listeners.add(listener);
    return () => listeners.delete(listener);
  };
  return {
    get,
    set(next) {
      value = next;
      for (const listener of listeners) listener();
    },
    use: () => useSyncExternalStore(subscribe, get),
  };
}

// Mock 和 PostgreSQL 共用 5173，但相同的图片或用户 ID 可能指向不同数据。
export function storageKey(key: string): string {
  const data = import.meta.env.VITE_NAIWA_DATA;
  return data ? key + ':' + data : key;
}

const [visit] = performance.getEntriesByType('navigation') as PerformanceNavigationTiming[];
/** 是刷新，或者从别的网站返回。浏览器要回到原来滚动到的地方，那时图片就得已经在页面上 */
const isReturning = visit?.type === 'reload' || visit?.type === 'back_forward';

/**
 * 刷新以后还在：离开页面时存下来，回来时读一次。只在这个标签页里，关掉就没有了。
 * save 拿到的 last 是上一次存的。访客在这个标签页里输入网址，打开了本站的另一页时，那是前一页的内容。
 * 返回前一页时还要用，所以 save 要把它一起留下
 */
export function keepOverReload<Saved>(name: string, save: (last: Saved | null) => Saved): Saved | null {
  const key = storageKey(name);
  const read = () => {
    try {
      return JSON.parse(sessionStorage.getItem(key) ?? 'null') as Saved | null;
    } catch {
      return null; // 存的内容坏了，或者浏览器不让读，就重新向接口取
    }
  };
  window.addEventListener('pagehide', () => {
    try {
      sessionStorage.setItem(key, JSON.stringify(save(read())));
    } catch {
      // 存不下，或者浏览器不让存
    }
  });
  return isReturning ? read() : null;
}
