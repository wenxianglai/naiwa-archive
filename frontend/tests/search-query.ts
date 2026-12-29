import type { Search } from '../naiwa.ts'

export const searchQuery: Search = {
  mode: 'text',
  q: '经典 大笑',
  sort: 'relevance',
  tag: ['经典', '艺术'],
  tag_mode: 'any',
  exclude_tag: ['艺术', '模式'],
  min_likes: 50,
  max_likes: 128,
  added_after: '2026-01-01',
  added_before: '2026-01-01',
}
