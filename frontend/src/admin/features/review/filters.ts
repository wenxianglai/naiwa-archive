import type { Entry, Names } from '../../data/api';
import { editedAt } from '../../data/drafts';
import { labelsFor, suggestionFor } from './opinion';

export const states = {
  all: '全部状态', untagged: '未添加标签', tagged: '已添加标签', loose: '未设置合集',
  grouped: '已设置合集', original: '未修改名称', duplicate: '疑似重复', edited: '有编辑记录',
};
export const orders = {
  priority: '存疑优先', queue: '队列顺序', edited: '最近编辑', newest: '最近导入', oldest: '最早导入',
  large: '文件从大到小', small: '文件从小到大', high: '分辨率从高到低', low: '分辨率从低到高', random: '随机顺序',
};

export interface Filters {
  format?: Entry['media_type'];
  state: keyof typeof states;
  order: keyof typeof orders;
  seed: number;
  tag: string;
  series: string;
}
export const defaults: Filters = { state: 'all', order: 'queue', seed: 0, tag: '', series: '' };
export const reviewDefaults: Filters = { ...defaults, order: 'priority' };
const priority = { no: 0, unsure: 1, unscanned: 2, yes: 3 };
export const duplicate = (entry: Entry) => Boolean(entry.similar || entry.twin);

export function progress(entries: readonly Entry[]) {
  const tags = new Set<string>();
  const collections = new Set<string>();
  let tagged = 0, grouped = 0, duplicates = 0;
  for (const entry of entries) {
    const { tag, series } = labelsFor(entry);
    if (tag.length) tagged++;
    tag.forEach((name) => tags.add(name));
    if (series) { grouped++; collections.add(series); }
    if (duplicate(entry)) duplicates++;
  }
  return { tagged, grouped, duplicates, tag: [...tags].sort(), series: [...collections].sort() };
}

/** 筛选与编辑共用同一份词表。零使用量也可选，不改变图库里的使用次数。 */
export function reviewNames(known: Names, pending: ReturnType<typeof progress>): Names {
  function options(field: 'tag' | 'series') {
    const existing = new Set(known[field].map(({ name }) => name));
    const local = pending[field].filter((name) => !existing.has(name));
    return [...known[field], ...local.map((name) => ({ name, count: 0 }))];
  }
  return { tag: options('tag'), series: options('series') };
}

// 同一轮随机排序中，改标签或切换筛选时不会重新洗牌。
function position(entry: Entry, { order, seed }: Filters) {
  const pixels = (entry.width ?? 0) * (entry.height ?? 0);
  switch (order) {
    case 'priority': return priority[entry.suggestion?.answer ?? entry.model?.answer ?? 'unscanned'];
    case 'edited': return -editedAt(entry.digest);
    case 'newest': return -(entry.imported_at ?? 0);
    case 'oldest': return entry.imported_at ?? 0;
    case 'large': return -entry.bytes;
    case 'small': return entry.bytes;
    case 'high': return -pixels;
    case 'low': return pixels || Infinity;
    case 'random': {
      let value = seed;
      for (const c of entry.digest) value = Math.imul(value ^ c.charCodeAt(0), 16777619);
      return value;
    }
    default: return 0;
  }
}

export function filterEntries(entries: readonly Entry[], filters: Filters, query = '') {
  const q = query.trim().toLowerCase();
  const result = entries.filter((entry) => {
    if (filters.format && (entry.media_type ?? 'static') !== filters.format) return false;
    if (!q && !filters.tag && !filters.series && filters.state === 'all') return true;
    const { name, tag, series } = labelsFor(entry);
    if (filters.tag && !tag.includes(filters.tag)) return false;
    if (filters.series && series !== filters.series) return false;
    if (q && ![entry.name, name, ...tag, series].join(' ').toLowerCase().includes(q)) return false;
    switch (filters.state) {
      case 'untagged': return !tag.length;
      case 'tagged': return !!tag.length;
      case 'grouped': return !!series;
      case 'loose': return !series;
      case 'original': return name === suggestionFor(entry).name;
      case 'duplicate': return duplicate(entry);
      case 'edited': return editedAt(entry.digest) > 0;
      default: return true;
    }
  });
  if (filters.order === 'queue') return result;
  return result.map((entry) => ({ entry, key: position(entry, filters) }))
    .sort((a, b) => a.key - b.key).map(({ entry }) => entry);
}
