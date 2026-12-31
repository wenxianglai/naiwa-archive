// 从图库算出每个合集或标签的张数、图片和封面。
import { useMemo } from 'react';
import type { Kind, Picture } from '../../data/api';
import { chosenCovers, coversAmong, useSavedCovers } from '../../data/covers';
import { names, pictures } from '../../data/library';

export interface Category {
  readonly name: string;
  /** 有几张图片在用，包括下架的。没有的才能删除 */
  readonly total: number;
  /** 展示中的图片，点赞多的在前面 */
  readonly shown: readonly Picture[];
  /** 合集最多三张，标签一张 */
  readonly covers: readonly Picture[];
}

/** 图库里展示中的所有图片，点赞多的在前面 */
export function useOnline(): readonly Picture[] {
  const all = pictures.use();
  return useMemo(() => all.filter(({ deleted }) => !deleted).sort((a, b) => b.likes - a.likes), [all]);
}

export function useCategories(kind: Kind, online: readonly Picture[]): readonly Category[] {
  const allNames = names.use()[kind];
  const savedCovers = useSavedCovers();
  return useMemo(
    () =>
      allNames.map(({ name, count: total }) => {
        const shown = online.filter(({ tag, series }) => (kind === 'tag' ? tag.includes(name) : series === name));
        const covers = coversAmong(kind, chosenCovers(savedCovers, kind, name), online, shown);
        return { name, total, shown, covers };
      }).sort((a, b) => b.total - a.total),
    [online, allNames, savedCovers, kind],
  );
}
