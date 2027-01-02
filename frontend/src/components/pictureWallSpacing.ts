import type { MediaInfo } from '../../naiwa';
import { arrangeWall, shortestColumn, TAIL_CARDS, type WallColumns, type WallItem } from './pictureWallLayout.ts';

export interface SpacingItem extends WallItem {
  readonly near: ReadonlySet<number>;
  readonly gif?: boolean;
}

interface IndexedItem extends SpacingItem {
  readonly index: number;
}

interface WallOrder {
  readonly columns: WallColumns;
  readonly pairs: ReadonlyMap<number, ReadonlySet<number>>;
  readonly pageSize: number;
  readonly end: boolean;
  readonly items: readonly IndexedItem[];
}

const noMatches = new Set<number>();

/** 保留已排好的整页。刷新时即使接口合并请求，也按相同的分页边界恢复。 */
export function spaceWall(
  pictures: readonly (WallItem & { readonly record?: MediaInfo })[],
  columns: WallColumns,
  pairs: ReadonlyMap<number, ReadonlySet<number>>,
  pageSize: number,
  end: boolean,
  last?: WallOrder,
): WallOrder {
  const reusable = last && last.columns === columns && last.pairs === pairs && last.pageSize === pageSize &&
    last.items.length <= pictures.length && last.items.every(({ index, id, width, height, gif }) => {
      const item = pictures[index];
      return item.id === id && item.width === width && item.height === height && (item.record?.media_type === 'gif') === gif;
    });
  if (reusable && last.items.length === pictures.length && last.end === end) return last;

  const reusableCount = reusable ? last.items.length - (last.end || last.items.length === pictures.length ? 1 : 0) : 0;
  const keep = Math.floor(Math.max(0, reusableCount) / pageSize) * pageSize;
  const items: IndexedItem[] = keep > 0 && last ? last.items.slice(0, keep) : [];
  for (let start = items.length; start < pictures.length; start += pageSize) {
    const page = pictures.slice(start, start + pageSize).map(({ id, width, height, record }, offset) => {
      const gif = record?.media_type === 'gif';
      return { id, width, height, gif, index: start + offset, near: gif ? noMatches : pairs.get(id) ?? noMatches };
    });
    // 冷启动首屏还没凑齐一页时，无解就等下一批，不能按原序展示冲突。
    const partial = !end && start === 0 && page.length < pageSize;
    items.push(...spacePage(items, page, columns, end && start + pageSize >= pictures.length, partial ? [] : page));
  }
  return { columns, pairs, pageSize, end, items };
}

function similar(a: SpacingItem, b: SpacingItem) {
  // 编号表可能早于换图生成，另一端的静态图也可能保留了指向 GIF 的关系。
  return !a.gif && !b.gif && (a.near.has(b.id) || b.near.has(a.id));
}

interface VerticalRange {
  readonly column: number;
  readonly top: number;
  readonly bottom: number;
}

// 拉平只动每列最后几张。试排从最早可能变化的位置开始，跨过这条线的长图也要保留。
function alignmentTail(previous: readonly SpacingItem[], ranges: readonly VerticalRange[], columns: WallColumns) {
  const bottoms: number[] = Array(columns.count).fill(0);
  // 小数间距下两次排版的加法顺序会影响舍入，保留从头排版的结果。
  if (!Number.isInteger(columns.gap)) return { items: previous, ranges, bottoms };
  const tops: number[][] = Array.from({ length: columns.count }, () => []);
  for (const { column, top } of ranges) tops[column].push(top);
  const firstTop = Math.min(...tops.map(col => col[col.length - TAIL_CARDS] ?? 0));
  let start = 0;
  while (start < ranges.length && ranges[start].bottom < firstTop) {
    const { column, bottom } = ranges[start++];
    bottoms[column] = bottom + columns.gap;
  }
  return { items: previous.slice(start), ranges: ranges.slice(start), bottoms };
}

// 拉平不改变同列顺序，只需复核相邻列的最终矩形。
function hasNoNewSideNeighbors(
  items: readonly SpacingItem[],
  columns: WallColumns,
  previousRanges: readonly VerticalRange[],
  initialBottoms: readonly number[],
) {
  const { places } = arrangeWall(items, columns, { count: 0, ids: [], columns: [] }, true, initialBottoms);
  const stacks: number[][] = Array.from({ length: columns.count }, () => []);
  for (const [i, place] of places.entries()) {
    const { column, top, height } = place;
    for (const side of [column - 1, column + 1]) {
      const stack = stacks[side];
      if (!stack) continue;
      for (let k = stack.length - 1; k >= 0; k--) {
        const j = stack[k];
        const other = places[j];
        if (other.top + other.height <= top) break;
        // 前页按落点从上到下排，j 先于 i。仅跳过拉平前就重叠的前页图片对。
        if (i < previousRanges.length && previousRanges[j].bottom > previousRanges[i].top) continue;
        if (other.top < top + height && similar(items[i], items[j])) return false;
      }
    }
    stacks[column].push(i);
  }
  return true;
}

/** 只返回本页的显示顺序。已显示的图片不换位，无解时默认保留原序。 */
export function spacePage<T extends SpacingItem>(
  previous: readonly T[],
  page: readonly T[],
  columns: WallColumns,
  alignBottom: boolean,
  fallback: readonly T[] = page,
): readonly T[] {
  if (page.length < 2) return page;
  const { count, width, gap } = columns;
  const next: number[] = Array(count).fill(0);
  const last: (T | undefined)[] = Array(count);
  const previousRanges: VerticalRange[] = [];
  const height = (item: T) => Math.round(width * item.height / item.width);
  for (const item of previous) {
    const c = shortestColumn(next);
    const bottom = next[c] + height(item);
    if (alignBottom) previousRanges.push({ column: c, top: next[c], bottom });
    next[c] = bottom + gap;
    last[c] = item;
  }

  const tail = alignBottom ? alignmentTail(previous, previousRanges, columns) : null;
  const heights = page.map(height);
  let degree: number[] | undefined;
  const used = page.map(() => false);
  const chosen: T[] = [];

  function priorities(weight: number, seed: number) {
    // 先按原顺序试排。需要调整优先级时，才统计整页各张图的相似图数量。
    if (!weight) return;
    degree ??= page.map(p => page.filter(q => p !== q && similar(p, q)).length);
    return degree.map((neighbors, i) => {
      const cost = i - weight * neighbors;
      if (!seed) return cost;
      // 固定种子改变尝试顺序，刷新或从详情返回时得到相同结果。
      seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
      return cost + 24 * seed / 4294967296;
    });
  }

  function attempt(radius: number, weight: number, seed = 0, deferSides = false) {
    let remaining = 1200;
    let endChecks = 8;
    const priority = priorities(weight, seed);

    function place(k: number): boolean {
      if (--remaining < 0) return false;
      if (k === page.length) {
        if (!tail) return true;
        endChecks--;
        return hasNoNewSideNeighbors([...tail.items, ...chosen], columns, tail.ranges, tail.bottoms);
      }
      // 未拉平时，最短列的落点只会下移。左右各列只有最后一张可能越过落点。
      const c = shortestColumn(next);
      const top = next[c];
      const above = last[c];
      const left = deferSides ? undefined : last[c - 1];
      const right = deferSides ? undefined : last[c + 1];
      const options: number[] = [];
      const due = k - radius;
      const limit = due >= 0 && !used[due] ? due : Math.min(page.length - 1, k + radius);
      for (let j = Math.max(0, due); j <= limit; j++) {
        if (used[j]) continue;
        const item = page[j];
        if (above && similar(item, above)) continue;
        if (left && next[c - 1] > top + gap && similar(item, left)) continue;
        if (right && next[c + 1] > top + gap && similar(item, right)) continue;
        options.push(j);
      }
      if (priority) options.sort((a, b) => priority[a] - priority[b]);
      for (const j of options) {
        used[j] = true;
        chosen[k] = page[j];
        last[c] = page[j];
        next[c] = top + heights[j] + gap;
        if (place(k + 1)) return true;
        used[j] = false;
        last[c] = above;
        next[c] = top;
        if (remaining <= 0 || endChecks <= 0) break;
      }
      return false;
    }
    return place(0);
  }

  // 先尽量保留原顺序。相似图密集时，优先放选择余地最小的图片。
  for (const radius of new Set([3, 6, 8, 12, 16, page.length])) {
    for (const weight of [0, 1, 2, 4]) {
      if (attempt(radius, weight)) return chosen;
    }
    if (radius >= page.length - 1) break;
  }
  for (let seed = 1; seed <= 32; seed++) {
    if (attempt(page.length, 4, seed)) return chosen;
  }
  // 拉平也可能消除左右重叠。末页再试一轮，只提前排除同列相邻。
  if (alignBottom) {
    for (let seed = 0; seed < 8; seed++) {
      if (attempt(page.length, seed ? 4 : 0, seed, true)) return chosen;
    }
  }
  return fallback;
}
