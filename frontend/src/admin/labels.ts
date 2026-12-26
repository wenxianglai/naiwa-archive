// 编辑控件里的合集和标签，控件在 components/LabelEditor.tsx。
import type { KeyboardEvent } from 'react';
import type { Labels } from './data/api';

export const LONGEST_NAME = 40; // 服务器只收 40 个字以内的名字

export interface TagChoice {
  readonly chosen: readonly string[];
  /** 输入框里写了一半、还没按回车的 */
  readonly text: string;
}

export interface SeriesChoice {
  /** null 是不放进合集，undefined 是不改 */
  readonly chosen: string | null | undefined;
  readonly text: string;
}

export interface LabelForm {
  readonly name: string;
  readonly tags: TagChoice;
  readonly series: SeriesChoice;
}

/** 哪个输入框写在这里面，没有在写就是 null */
export type LabelField = 'name' | 'tags';

/** 焦点是不是写在合集和标签的控件里，在哪一格 */
export function focusedField(): LabelField | null {
  const editor = document.activeElement?.closest('.label-editor');
  if (!editor) return null;
  return document.activeElement?.id === 'picture-name' ? 'name' : 'tags';
}

/** 一段文字里的标签，用逗号或顿号分开 */
export const splitTags = (text: string): readonly string[] => [
  ...new Set(
    text
      .split(/[,，、]+/)
      .map((name) => name.trim())
      .filter(Boolean),
  ),
];

/** 选好的，加上还没按回车的 */
export function tagsIn({ chosen, text }: TagChoice): readonly string[] {
  const written = splitTags(text).map((name) => [...name].slice(0, LONGEST_NAME).join(''));
  return [...new Set([...chosen, ...written])];
}

/** 还没按回车的也算 */
export const seriesIn = ({ chosen, text }: SeriesChoice) => text.trim() || chosen;

export const formOf = ({ name, tag, series }: Labels): LabelForm => ({
  name: name ?? '',
  tags: { chosen: tag, text: '' },
  series: { chosen: series, text: '' },
});

export const labelsIn = ({ name, tags, series }: LabelForm): Labels => ({
  name: name.trim() || null,
  tag: tagsIn(tags),
  series: seriesIn(series) ?? null,
});

/** 按的是不是“写完了”的回车。用输入法时，第一次回车是选字。Safari 在这时不给 isComposing，只给 229 */
export const isEnter = ({ key, nativeEvent }: KeyboardEvent) =>
  key === 'Enter' && !nativeEvent.isComposing && nativeEvent.keyCode !== 229;
