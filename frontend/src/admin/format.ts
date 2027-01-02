import type { RestoreIssue } from './data/api';

const twoDigits = (number: number) => String(number).padStart(2, '0');

export const restoreReason = (issues: readonly RestoreIssue[]) =>
  issues.map((issue) => (issue === 'watermark' ? '水印' : '模糊或分辨率低')).join('、');

export function restoreAction(issues: readonly RestoreIssue[]) {
  if (issues.includes('watermark')) return issues.includes('unclear') ? '先去水印再高清' : '仅去水印';
  return issues.includes('unclear') ? '仅高清' : '保留原图';
}

/** 图片的编号，和网站上的一样：42 → NW-000042 */
export const codeOf = (id: number) => `NW-${String(id).padStart(6, '0')}`;

interface Named {
  readonly id: number;
  readonly name: string | null;
}

export const nameOf = ({ id, name }: Named): string => name ?? codeOf(id);

/** 消息的开头，后面直接写“已保存”：有名称就是「名称」，没有就是编号和一个空格 */
export const mention = ({ id, name }: Named): string => (name ? `「${name}」` : `${codeOf(id)} `);

/** 8123 → 8,123 */
export const count = (number: number) => number.toLocaleString('en-US');

const MOST_NAMED = 3;

/** 最多说三个名字，后面的用“等”代替 */
export const someOf = (names: readonly string[]) =>
  names.slice(0, MOST_NAMED).join('、') + (names.length > MOST_NAMED ? ' 等' : '');

/** 图片的尺寸，例如 720×800 */
export const sizeOf = ({ naturalWidth, naturalHeight }: HTMLImageElement) =>
  naturalWidth ? `${naturalWidth}×${naturalHeight}` : '打不开';

/** 地方很窄时用：34210 → 3.4万 */
export const shortCount = (number: number) =>
  number < 10_000 ? count(number) : number.toLocaleString('zh-CN', { notation: 'compact' });

/** 2026.12.24 */
export function dateOf(time: string): string {
  const date = new Date(time);
  return `${date.getFullYear()}.${twoDigits(date.getMonth() + 1)}.${twoDigits(date.getDate())}`;
}

/** 12.24 21:14 */
export function timeOf(time: string): string {
  const date = new Date(time);
  const day = `${twoDigits(date.getMonth() + 1)}.${twoDigits(date.getDate())}`;
  return `${day} ${twoDigits(date.getHours())}:${twoDigits(date.getMinutes())}`;
}

/** 同一天和前一天以本地日历为准。 */
export function recentTime(time: string, now = new Date()): string {
  const stamp = timeOf(time);
  const day = dateOf(time);
  if (day === dateOf(now.toISOString())) return '今天 ' + stamp.slice(-5);
  const yesterday = new Date(now);
  yesterday.setDate(yesterday.getDate() - 1);
  return day === dateOf(yesterday.toISOString()) ? '昨天 ' + stamp.slice(-5) : stamp;
}

/** 文件的大小：25012 → 25 KB */
export function weightOf(bytes: number): string {
  const kilobytes = bytes / 1024;
  return kilobytes < 1024 ? `${Math.ceil(kilobytes)} KB` : `${(kilobytes / 1024).toFixed(1)} MB`;
}
