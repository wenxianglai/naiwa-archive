// 和网站的 store.ts 里的小仓库一样，但是内容存在浏览器里。
import { createStore } from '../../data/store';

/** 存在浏览器里的内容，几个标签页共用，关掉后台以后还在。parse 只留下能用的部分，没有存过时拿到 null */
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
