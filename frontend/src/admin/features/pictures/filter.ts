// 图片页的筛选。它写在地址里，例如 #/pictures?series=经典&state=down，所以刷新以后还在。
import type { Picture } from '../../data/api';
import { codeOf } from '../../format';

export interface Status {
  /** 地址里的 state */
  readonly value: string;
  readonly name: string;
  readonly isIn: (picture: Picture) => boolean;
}

const ANY_STATUS: Status = { value: '', name: '全部状态', isIn: () => true };

export const STATUSES: readonly Status[] = [
  ANY_STATUS,
  { value: 'shown', name: '展示中', isIn: ({ deleted }) => !deleted },
  { value: 'down', name: '已下架', isIn: ({ deleted }) => deleted },
  { value: 'untagged', name: '还没加标签', isIn: ({ deleted, tag }) => !deleted && tag.length === 0 },
  { value: 'credited', name: '已指定投稿人', isIn: (p) => !p.deleted && p.contributor_id != null },
  { value: 'uncredited', name: '未指定投稿人', isIn: (p) => !p.deleted && p.contributor_id == null },
];

export interface Filter {
  readonly q: string;
  readonly tag: string;
  /** '' 是全部，null 是没有合集的 */
  readonly series: string | null;
  readonly status: Status;
}

export const NO_FILTER: Filter = { q: '', tag: '', series: '', status: ANY_STATUS };

export const readFilter = (params: URLSearchParams): Filter => ({
  q: params.get('q') ?? '',
  tag: params.get('tag') ?? '',
  series: params.has('series') ? params.get('series') || null : '',
  status: STATUSES.find(({ value }) => value === params.get('state')) ?? ANY_STATUS,
});

export function writeFilter({ q, tag, series, status }: Filter): URLSearchParams {
  const params = new URLSearchParams();
  if (q) params.set('q', q);
  if (tag) params.set('tag', tag);
  if (series !== '') params.set('series', series ?? '');
  if (status.value) params.set('state', status.value);
  return params;
}

export function isFound(picture: Picture, { q, tag, series, status }: Filter): boolean {
  const text = `${picture.name ?? ''} ${codeOf(picture.id)} ${picture.tag.join(' ')} ${picture.series ?? ''}`.toLowerCase();
  return (
    (series === '' || picture.series === series) &&
    (tag === '' || picture.tag.includes(tag)) &&
    status.isIn(picture) &&
    (/^投稿人\s*#\d+$/.test(q)
      ? picture.contributor_id === Number(q.split('#')[1])
      : text.includes(q.toLowerCase()))
  );
}

export interface Sort {
  readonly key: 'date' | 'likes' | 'name';
  /** -1 是新的或多的在前，1 反过来 */
  readonly direction: 1 | -1;
}

export function sortPictures(pictures: readonly Picture[], { key, direction }: Sort): readonly Picture[] {
  if (key === 'name') {
    const collator = new Intl.Collator('zh-CN', { numeric: true });
    return [...pictures].sort((a, b) =>
      (collator.compare(a.name ?? codeOf(a.id), b.name ?? codeOf(b.id)) || a.id - b.id) * direction);
  }
  const valueOf = (picture: Picture) => (key === 'likes' ? picture.likes : Date.parse(picture.created_at));
  return [...pictures].sort((a, b) => (valueOf(a) - valueOf(b) || a.id - b.id) * direction);
}
