const twoDigits = (number: number) => String(number).padStart(2, '0');

/** 图片的编号，和网站上的一样：42 → NW-000042 */
export const codeOf = (id: number) => `NW-${String(id).padStart(6, '0')}`;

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

/** 文件的大小：25012 → 25 KB */
export function weightOf(bytes: number): string {
  const kilobytes = bytes / 1024;
  return kilobytes < 1024 ? `${Math.ceil(kilobytes)} KB` : `${(kilobytes / 1024).toFixed(1)} MB`;
}
