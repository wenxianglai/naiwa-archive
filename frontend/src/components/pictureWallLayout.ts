export interface WallColumns {
  readonly count: number;
  readonly width: number;
  readonly gap: number;
}

export interface WallPlaced {
  readonly count: number;
  readonly ids: readonly number[];
  readonly columns: readonly number[];
}

export interface WallPlace {
  column: number;
  top: number;
  height: number;
}

export interface WallItem {
  readonly id: number;
  readonly width: number;
  readonly height: number;
}

/** 底部拉平时每列最多微调最后几张，避免长列表加载末页时上方画面跳动 */
export const TAIL_CARDS = 6;

/** 高度相同取最左列，让试排和最终排版的落点一致。 */
export function shortestColumn(bottoms: readonly number[]): number {
  let column = 0;
  for (let i = 1; i < bottoms.length; i++) {
    if (bottoms[i] < bottoms[column]) column = i;
  }
  return column;
}

function distributeHeights(current: readonly number[], desiredContent: number): number[] {
  const total = current.reduce((sum, h) => sum + h, 0);
  const scale = desiredContent / total;
  const raw = current.map((h) => h * scale);
  const heights = raw.map((value) => Math.max(1, Math.floor(value)));
  let remainder = desiredContent - heights.reduce((sum, h) => sum + h, 0);

  if (remainder > 0) {
    const order = raw
      .map((value, i) => ({ i, frac: value - heights[i] }))
      .sort((a, b) => b.frac - a.frac);
    for (let k = 0; k < remainder; k++) {
      heights[order[k % order.length].i] += 1;
    }
  } else if (remainder < 0) {
    const order = raw
      .map((value, i) => ({ i, frac: value - heights[i] }))
      .sort((a, b) => a.frac - b.frac);
    let safety = order.length * 4 + Math.abs(remainder);
    let k = 0;
    while (remainder < 0 && safety-- > 0) {
      const idx = order[k % order.length].i;
      k += 1;
      if (heights[idx] > 1) {
        heights[idx] -= 1;
        remainder += 1;
      }
    }
  }

  return heights;
}

/**
 * 算出每张图片放在哪里。和上次一样的开头留在原来的列，从第一张不一样的开始重新放。
 * 到达列表末尾（alignBottom）时，将各列底部最多 TAIL_CARDS 张按比例微调，让列底严格齐平。
 */
export function arrangeWall(
  pictures: readonly WallItem[],
  { count, width, gap }: WallColumns,
  last: WallPlaced,
  alignBottom: boolean,
  initialBottoms?: readonly number[],
) {
  const bottoms: number[] = initialBottoms?.slice() ?? Array(count).fill(0);
  const colIndices: number[][] = Array.from({ length: count }, () => []);
  let isSame = last.count === count;
  const places: WallPlace[] = pictures.map((picture, index) => {
    isSame &&= last.ids[index] === picture.id;
    const column = isSame ? last.columns[index] : shortestColumn(bottoms);
    const height = Math.round((width * picture.height) / picture.width);
    const top = bottoms[column];
    bottoms[column] += height + gap;
    colIndices[column].push(index);
    return { column, top, height };
  });

  const placed: WallPlaced = {
    count,
    ids: pictures.map(({ id }) => id),
    columns: places.map(({ column }) => column),
  };

  if (pictures.length === 0) {
    return { places, height: 0, placed };
  }

  const nonEmptyCols = colIndices
    .map((indices, col) => ({ col, indices }))
    .filter(({ indices }) => indices.length > 0);

  if (alignBottom && nonEmptyCols.length >= 2) {
    const colBottoms = nonEmptyCols.map(({ col }) => bottoms[col] - gap);
    const minBottom = Math.min(...colBottoms);
    const maxBottom = Math.max(...colBottoms);

    if (maxBottom > minBottom) {
      const tails = nonEmptyCols.map(({ col, indices }, i) => {
        const tail = indices.slice(-TAIL_CARDS);
        const anchorTop = places[tail[0]].top;
        const tailGaps = (tail.length - 1) * gap;
        return {
          col,
          tail,
          anchorTop,
          tailGaps,
          naturalBottom: colBottoms[i],
        };
      });

      const minValidTarget = Math.max(
        ...tails.map(({ anchorTop, tailGaps, tail }) => anchorTop + tailGaps + tail.length),
      );
      const targetHeight = Math.max(minValidTarget, Math.round((minBottom + maxBottom) / 2));

      for (const { tail, anchorTop, tailGaps } of tails) {
        const desiredContent = targetHeight - anchorTop - tailGaps;
        const currentHeights = tail.map((idx) => places[idx].height);
        const nextHeights = distributeHeights(currentHeights, desiredContent);
        let cursor = anchorTop;
        for (let j = 0; j < tail.length; j++) {
          const place = places[tail[j]];
          place.top = cursor;
          place.height = nextHeights[j];
          cursor += nextHeights[j] + gap;
        }
      }

      return { places, height: targetHeight, placed };
    }
  }

  return {
    places,
    height: Math.max(0, ...bottoms) - gap,
    placed,
  };
}
