// 把模型看得清楚的图片一起通过。这里不管画面怎么显示。
import type { Entry } from '../../data/api';
import { api, NoConnection } from '../../data/api';
import { dropDraft } from '../../data/drafts';
import { count, someOf } from '../../format';
import { doEach } from '../../messages';
import { isIn, labelsFor } from './opinion';

/** 要一起通过的图片。通过的时候会改它，所以连不上后台时可以接着通过 */
export interface Round {
  /** 还没有通过的 */
  readonly left: Entry[];
  /** 通过了的，是它们的编号 */
  readonly accepted: number[];
  readonly refused: { readonly name: string; readonly reason: string }[];
}

/**
 * 一张一张地通过，一张收不了不会挡住别的。连不上后台时停在那里，再叫一次就接着通过。
 * 这要好一会儿，有的图片可能已经自己决定过了，isWaiting 说它还在不在等
 */
export async function acceptRound(round: Round, isWaiting: (entry: Entry) => boolean): Promise<void> {
  await doEach([...round.left], '正在通过', async (entry) => {
    try {
      if (isIn('clear', entry) && isWaiting(entry)) {
        const { status, id } = await api.accept(entry, labelsFor(entry), 'bulk');
        dropDraft(entry.digest);
        if (status === 'imported') round.accepted.push(id);
      }
    } catch (error) {
      if (error instanceof NoConnection) throw error;
      round.refused.push({ name: entry.name, reason: (error as Error).message });
    }
    round.left.shift();
  });
}

export function describeRound({ left, accepted, refused }: Round): string {
  const reasons = refused.map(({ name, reason }) => `${name}（${reason}）`);
  return [
    `${count(accepted.length)} 张已通过`,
    refused.length > 0 && `${count(refused.length)} 张没有通过：${someOf(reasons)}`,
    left.length > 0 && `还有 ${count(left.length)} 张没有通过`,
  ]
    .filter(Boolean)
    .join('，');
}
