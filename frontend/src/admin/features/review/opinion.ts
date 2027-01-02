// 模型怎么看等审核的图片：哪些可以一起通过，哪些要自己看。
import type { Entry, Labels } from '../../data/api';
import { readDraft, useDraft } from '../../data/drafts';
import { codeOf, restoreAction, weightOf } from '../../format';
import { LONGEST_NAME } from '../../labels';

export type Group = 'all' | 'clear' | 'rest' | 'restore';

export const assessment = { yes: '是奶蛙', no: '不是奶蛙', unsure: '不确定' };

export function sameSuggestion(a: Entry['suggestion'], b: Entry['suggestion']) {
  if (!a || !b) return !a && !b;
  return a.version === b.version && a.answer === b.answer && a.name === b.name && a.series === b.series &&
    a.tag.length === b.tag.length && a.tag.every((tag, i) => tag === b.tag[i]);
}

export const GROUPS: readonly (readonly [Group, string])[] = [
  ['all', '全部'],
  ['clear', '模型建议通过'],
  ['rest', '其他待审'],
  ['restore', '待修复'],
];

/** 为什么要自己看 */
interface Doubt {
  readonly verdict: 'no' | 'unsure' | 'similar' | 'twin';
  /** 写在队列里的 */
  readonly note: string;
  /** 写在表单最上面的 */
  readonly text: string;
  /** 退回时最可能的原因 */
  readonly reason: string | null;
}

function modelDoubt({ model, suggestion }: Entry): Doubt | null {
  if (suggestion) return null; // 云端建议不预选退回原因
  if (model?.answer === 'no') return { verdict: 'no', note: '模型觉得不是', text: '模型觉得不是奶蛙', reason: '不是奶蛙' };
  if (model?.answer === 'unsure') return { verdict: 'unsure', note: '模型说不准', text: '模型说不准是不是奶蛙', reason: null };
  return null;
}

/** 没有什么要注意时返回 null */
export function doubtAbout(entry: Entry): Doubt | null {
  if (entry.similar) return { verdict: 'similar', note: '可能重复', text: '馆里已经有一张很像的', reason: '重复了' };
  if (entry.twin) return { verdict: 'twin', note: '可能重复', text: '队列里还有一张很像的', reason: '重复了' };
  return modelDoubt(entry);
}

export function isIn(group: Group, entry: Entry): boolean {
  if (group === 'all') return true;
  if (entry.restore_issues?.length) return group === 'restore';
  const clear = !entry.suggestion && entry.model?.answer === 'yes' && !entry.indexing && !doubtAbout(entry);
  return group === (clear ? 'clear' : 'rest');
}

// 本地文件的四位序号与收录后的 NW 编号无关。只拆开「四位数字 + 空白 + 标题」。
const PREFIX = /^(\d{4})\s+(?=\S)/;
const stemOf = (filename: string) => filename.replace(/\.(?:jpe?g|png)$/i, '').trim();
const limited = (text: string) => [...text].slice(0, LONGEST_NAME).join('').trimEnd() || null;

export function reviewName(filename: string): string | null {
  return limited(stemOf(filename).replace(PREFIX, ''));
}

/** 带编号的文件在标题下单独显示编号和大小，保留前导零。 */
export function numberedSize(entry: Entry): string | null {
  const number = stemOf(entry.name).match(PREFIX)?.[1];
  return number ? `${number} · ${weightOf(entry.bytes)}` : null;
}

function filenameSuggestion(name: string): string | null {
  const stem = stemOf(name).replace(PREFIX, '');
  return /^(?:(?:NW-)?\d+|[a-f\d]{32,})$/i.test(stem) ? null : limited(stem);
}

/** 清单和人工草稿优先。只有没有指定名称时，才依次尝试来源、模型建议和文件名。 */
export function suggestionFor({ model, suggestion, name, state, draft, source_title }: Entry): Labels {
  const advice = suggestion ?? model;
  return {
    name: state === 'waiting'
      ? limited(source_title?.trim() || '') ?? limited(suggestion?.name?.trim() || '') ?? filenameSuggestion(name)
      : null,
    tag: advice?.tag ?? [],
    series: advice?.series ?? null,
    ...(state === 'waiting' && draft),
  };
}

/** 合集和标签都还是模型选的，没有改过 */
export const isSuggested = ({ model }: Entry, { tag, series }: Labels) =>
  model?.series != null && series === model.series && tag.join() === model.tag.join();

export function labelsFor(entry: Entry): Labels {
  const defaults = suggestionFor(entry);
  return readDraft(entry.digest, defaults.name) ?? defaults;
}

export function useEntryLabels(entry: Entry): Labels {
  const defaults = suggestionFor(entry);
  return useDraft(entry.digest, defaults.name) ?? defaults;
}

/** 兼容旧版模型退回的图片，方便人工复核 */
export const isModelsReason = ({ reason, model }: Entry) => reason === '不是奶蛙' && model?.answer === 'no';

/** 队列里最要紧的一句：编号、为什么退回，或者为什么要自己看。都没有就是 '' */
export function remarkOn(entry: Entry): string {
  if (entry.state === 'accepted') return codeOf(entry.meme!);
  if (entry.state === 'rejected') return isModelsReason(entry) ? '模型觉得不是奶蛙' : entry.reason!;
  const action = entry.restore_issues?.length ? restoreAction(entry.restore_issues) : '';
  const duplicate = (entry.similar || entry.twin) && '可能重复';
  return [action, modelDoubt(entry)?.note, duplicate, entry.indexing && '查重中'].filter(Boolean).join(' · ');
}
