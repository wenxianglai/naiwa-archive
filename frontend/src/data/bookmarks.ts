// 收藏。接口里还没有，所以暂时存在浏览器里，只有这台设备看得到。
// 以后接口有了收藏，只要改这一个文件
import { createSavedStore } from './store';

/** 收藏了的图片的 ID */
const bookmarks = createSavedStore('naiwa-bookmarks', (saved): readonly number[] =>
  Array.isArray(saved) ? saved.filter((id) => typeof id === 'number') : [],
);

export const useIsBookmarked = (id: number): boolean => bookmarks.use().includes(id);

export function toggleBookmark(id: number): void {
  bookmarks.update((ids) => (ids.includes(id) ? ids.filter((other) => other !== id) : [...ids, id]));
}
