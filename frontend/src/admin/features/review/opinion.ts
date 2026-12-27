// 模型怎么看等审核的图片：哪些可以一起通过，哪些要自己看。模型没有看过时，审核页和以前一样。
import type { Entry, Labels } from '../../data/api';
import { readDraft } from '../../data/drafts';
import { codeOf, restoreAction } from '../../format';
import { LONGEST_NAME } from '../../labels';

export type Group = 'all' | 'clear' | 'rest' | 'restore';

export const GROUPS: readonly (readonly [Group, string])[] = [
  ['all', '全部'],
  ['clear', '是奶蛙'],
  ['rest', '要自己看'],
  ['restore', '待修复'],
];

/** 为什么要自己看 */
interface Doubt {
  /** 写在队列里的 */
  readonly note: string;
  /** 写在表单最上面的 */
  readonly text: string;
  /** 退回时最可能的原因 */
  readonly reason: string | null;
}

/** 没有什么要注意时返回 null */
export function doubtAbout({ similar, twin, model }: Entry): Doubt | null {
  if (similar) return { note: '可能重复', text: '馆里已经有一张很像的', reason: '重复了' };
  if (twin) return { note: '可能重复', text: '队列里还有一张很像的', reason: '重复了' };
  if (model?.answer === 'no') return { note: '模型觉得不是', text: '模型觉得不是奶蛙', reason: '不是奶蛙' };
  if (model?.answer === 'unsure') return { note: '模型说不准', text: '模型说不准是不是奶蛙', reason: null };
  return null;
}

export function isIn(group: Group, entry: Entry): boolean {
  if (group === 'all') return true;
  if (entry.restore_issues?.length) return group === 'restore';
  const clear = entry.model?.answer === 'yes' && !doubtAbout(entry);
  return group === (clear ? 'clear' : 'rest');
}

function suggestedName({ source_title, name }: Entry): string | null {
  const stem = name.replace(/\.[^.]+$/, '').trim().replace(/^\d{4}\s+/, '');
  const identifier = /^(?:(?:NW-)?\d+|[a-f\d]{32,})$/i.test(stem);
  const title = source_title?.trim() || (identifier ? '' : stem);
  return [...title].slice(0, LONGEST_NAME).join('').trimEnd() || null;
}

/** 来源名称或文件名，以及模型选的合集和标签 */
export const suggestionFor = (entry: Entry): Labels => ({
  name: suggestedName(entry),
  tag: entry.model?.tag ?? [],
  series: entry.model?.series ?? null,
});

/** 合集和标签都还是模型选的，没有改过 */
export const isSuggested = ({ model }: Entry, { tag, series }: Labels) =>
  model?.series != null && series === model.series && tag.join() === model.tag.join();

/** 草稿没写名称时才补上，手动清空的 null 要保留 */
export const labelsFor = (entry: Entry, draft = readDraft(entry.digest)): Labels =>
  draft ? { name: suggestedName(entry), ...draft } : suggestionFor(entry);

/** 退回的原因就是模型觉得的。多半是 ask_model.py 自己退回的，还没有人看过 */
export const isModelsReason = ({ reason, model }: Entry) => reason === '不是奶蛙' && model?.answer === 'no';

/** 队列里最要紧的一句：编号、为什么退回，或者为什么要自己看。都没有就是 '' */
export function remarkOn(entry: Entry): string {
  if (entry.state === 'accepted') return codeOf(entry.meme!);
  if (entry.state === 'rejected') return isModelsReason(entry) ? '模型觉得不是奶蛙' : entry.reason!;
  const action = entry.restore_issues && restoreAction(entry.restore_issues);
  return [action, doubtAbout(entry)?.note].filter(Boolean).join(' · ');
}
