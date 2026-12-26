// 页面共用的内容都放在这样的小仓库里：账号、图片、分类、评论和收藏。内容变了以后，用到它的组件会重新显示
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

/** 存在浏览器里的内容，几个标签页共用，关掉网站以后还在。parse 只留下能用的部分，没有存过时拿到 null */
export function createSavedStore<Value>(key: string, parse: (saved: unknown) => Value) {
  const read = (): Value => {
    try {
      return parse(JSON.parse(localStorage.getItem(key) ?? 'null'));
    } catch {
      return parse(null); // 存的内容坏了，或者浏览器不让读
    }
  };
  const store = createStore(read());
  let isSaved = true;

  // 别的标签页改了。key 是 null 时，浏览器里存的内容都清空了
  window.addEventListener('storage', (event) => {
    if (event.key === key || event.key === null) store.set(read());
  });

  return {
    use: store.use,
    update(change: (now: Value) => Value): void {
      // 先再读一次，这样不会盖掉别的标签页刚写的。上次没有存下来的话，只有这个页面自己还记得
      const next = change(isSaved ? read() : store.get());
      store.set(next);
      try {
        localStorage.setItem(key, JSON.stringify(next));
        isSaved = true;
      } catch {
        isSaved = false; // 存不下，或者浏览器不让存，刷新以后就没有了
      }
    },
  };
}

const [visit] = performance.getEntriesByType('navigation') as PerformanceNavigationTiming[];
/** 是刷新，或者从别的网站返回。浏览器要回到原来滚动到的地方，那时图片就得已经在页面上 */
const isReturning = visit?.type === 'reload' || visit?.type === 'back_forward';

/**
 * 刷新以后还在：离开页面时存下来，回来时读一次。只在这个标签页里，关掉就没有了。
 * save 拿到的 last 是上一次存的。访客在这个标签页里输入网址，打开了本站的另一页时，那是前一页的内容。
 * 返回前一页时还要用，所以 save 要把它一起留下
 */
export function keepOverReload<Saved>(key: string, save: (last: Saved | null) => Saved): Saved | null {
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
