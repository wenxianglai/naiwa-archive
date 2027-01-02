// 动态页的数字：每件事是哪一天、几点做的，每一格各有多少次。
// 日子都是整数，从 1970 年 1 月 1 日数起，所以前一天总是少 1。
import type { IconName } from '../../../components/Icon';
import type { Action } from '../../data/api';

/** 后台给多少天的，和 backend/admin/dashboard.py 的 ACTIVITY_DAYS 一样，刚好 12 周 */
export const ALL_DAYS = 84;
const DAY_LENGTH = 24 * 60 * 60 * 1000;

export interface ActionKind {
  readonly kind: Action['kind'];
  readonly name: string;
  readonly icon: IconName;
}

/** 在一根柱子里从下往上叠的顺序 */
export const KINDS: readonly ActionKind[] = [
  { kind: 'like', name: '点赞', icon: 'thumb-up-filled' },
  { kind: 'comment', name: '评论', icon: 'comment' },
  { kind: 'save', name: '收藏', icon: 'star-filled' },
  { kind: 'submit', name: '投稿', icon: 'upload' },
];

export interface DayAction extends Action {
  readonly day: number;
  /** 那天的第几分钟 */
  readonly minute: number;
}

export const dayOf = (time: Date) => Date.UTC(time.getFullYear(), time.getMonth(), time.getDate()) / DAY_LENGTH;
export const minuteOf = (time: Date) => time.getHours() * 60 + time.getMinutes();

export function withDay(action: Action): DayAction {
  const time = new Date(action.at);
  return { ...action, day: dayOf(time), minute: minuteOf(time) };
}

/** 2026-12-24，写在地址里 */
export const isoDate = (day: number) => new Date(day * DAY_LENGTH).toISOString().slice(0, 10);

const partsOf = (day: number) => isoDate(day).split('-').map(Number);
export const monthOf = (day: number) => partsOf(day)[1];

/** 12.24 */
export function shortDate(day: number): string {
  const [, month, date] = partsOf(day);
  return `${month}.${String(date).padStart(2, '0')}`;
}

/** 12 月 24 日 */
export function longDate(day: number): string {
  const [, month, date] = partsOf(day);
  return `${month} 月 ${date} 日`;
}

/** 19:34 */
export const clock = (minute: number) => `${Math.floor(minute / 60)}:${String(minute % 60).padStart(2, '0')}`;

/** 这一天，或者它前面最近的星期一。第 0 天是星期四 */
export const mondayBefore = (day: number) => day - ((day + 3) % 7);

/** 画出来的一段时间，最后一天是今天。12 周时一格是一周，其他时候一格是一天 */
export interface Period {
  readonly name: string;
  readonly first: number;
  readonly days: number;
  readonly slotDays: number;
}

export const periodsUntil = (today: number): readonly Period[] => [
  { name: '7 天', first: today - 6, days: 7, slotDays: 1 },
  { name: '30 天', first: today - 29, days: 30, slotDays: 1 },
  { name: '12 周', first: today - ALL_DAYS + 1, days: ALL_DAYS, slotDays: 7 },
];

export const slotOf = ({ first, slotDays }: Period, day: number) => Math.floor((day - first) / slotDays);

export function slotName({ first, slotDays }: Period, slot: number): string {
  const from = first + slot * slotDays;
  return slotDays === 1 ? longDate(from) : `${shortDate(from)} – ${shortDate(from + slotDays - 1)}`;
}

/** 每一格有几次 */
export function countSlots(actions: readonly DayAction[], period: Period): readonly number[] {
  const counts = Array<number>(period.days / period.slotDays).fill(0);
  for (const { day } of actions) counts[slotOf(period, day)] += 1;
  return counts;
}

/** 坐标轴最高的刻度。它的一半也是整数 */
export const axisTop = (highest: number) =>
  [4, 6, 8, 10, 12, 16, 20, 24, 30, 40, 50, 60, 80, 100, 120, 160, 200, 300, 400, 600, 800, 1000].find(
    (top) => top >= highest,
  ) ?? Math.ceil(highest / 1000) * 1000;

/** 格子有多深：0 是一次也没有，1 到 4 越来越深 */
export const shadeOf = (count: number, highest: number) =>
  count === 0 ? 0 : 1 + [0.15, 0.35, 0.6].filter((part) => count > highest * part).length;

/** 每张图片在这一天里的位置，是整条线的百分之几。离得太近的往旁边让一点，不会完全叠在一起 */
export function placesOf(minutes: readonly number[]): readonly number[] {
  const gap = Math.min(4.1, 96 / (minutes.length - 1));
  const places: number[] = [];
  for (const minute of minutes) {
    const place = Math.max(2, (minute / (24 * 60)) * 100);
    places.push(places.length > 0 ? Math.max(place, places[places.length - 1] + gap) : place);
  }
  let end = 98;
  for (let index = places.length - 1; index >= 0; index--) {
    places[index] = Math.min(places[index], end);
    end = places[index] - gap;
  }
  return places;
}
