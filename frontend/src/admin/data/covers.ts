// 自己给合集和标签选的封面。图库里还没有地方放，所以只存在这个浏览器里，网站上还是点赞最多的。
import { createSavedStore } from '../../data/store';
import type { Kind, Picture } from './api';

/** 有几张封面 */
export const COVER_COUNT = { series: 3, tag: 1 } as const;

/** 例如 "series:经典原图" → [12, 3, 40]，是图片的编号 */
type SavedCovers = Readonly<Record<string, readonly number[]>>;

const covers = createSavedStore<SavedCovers>('naiwa-admin-covers', (saved) =>
  Object.fromEntries(Object.entries(saved ?? {}).filter(([, ids]) => Array.isArray(ids))),
);
const keyOf = (kind: Kind, name: string) => `${kind}:${name}`;

export const useSavedCovers = covers.use;

/** 没有选过就是空的 */
export const chosenCovers = (saved: SavedCovers, kind: Kind, name: string) => saved[keyOf(kind, name)] ?? [];

/** ids 是空的，就回到点赞最多的 */
export function chooseCovers(kind: Kind, name: string, ids: readonly number[]): void {
  covers.update((saved) => ({ ...saved, [keyOf(kind, name)]: ids }));
}

/** 改名以后，选好的封面跟着新名字。原来的名字也留着，撤销改名时还要用 */
export function copyCovers(kind: Kind, name: string, newName: string): void {
  covers.update((saved) => ({ ...saved, [keyOf(kind, newName)]: chosenCovers(saved, kind, name) }));
}

/**
 * 选好的封面，不够时用这个名字里点赞最多的补上。online 是所有展示中的图片，选好的从那里找：
 * 新建时还没有图片，封面是从整个图库里选的。
 */
export function coversAmong(
  kind: Kind,
  chosen: readonly number[],
  online: readonly Picture[],
  shown: readonly Picture[],
): readonly Picture[] {
  const found = chosen.flatMap((id) => online.find((picture) => picture.id === id) ?? []);
  return [...new Set([...found, ...shown])].slice(0, COVER_COUNT[kind]);
}
