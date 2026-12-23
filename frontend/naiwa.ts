// 浏览器端示例，无框架依赖。前端可以复制本文件并按需改造。
export type Meme = { id: number; tag: string[]; series: string | null; likes: number }
export type Page = { data: Meme[]; liked_ids: number[]; total: number; next_cursor: string | null }
export type Detail = { data: Meme; liked_ids: number[] }
export type Facets = { data: { name: string; count: number }[] }
export type LikeResult = { data: { id: number; liked: boolean; likes: number } }
export type Pagination = { limit?: number; cursor?: string | null }
export type Search = Pagination & {
  q?: string
  tag?: string[]
  series?: string | null
  sort?: 'newest' | 'oldest' | 'likes'
}
export type Size = 320 | 640 | 'original'
export class ApiError extends Error {
  status: number
  code: string
  constructor(status: number, code: string, message: string) {
    super(message)
    this.status = status
    this.code = code
  }
}

export function createNaiwa(base = '/api/v1') {
  const root = base.replace(/\/+$/, '')
  async function request<T>(path: string, method = 'GET', params: Search = {}): Promise<T> {
    const qs = new URLSearchParams()
    for (const [key, value] of Object.entries(params)) {
      if (value == null || value === '') continue
      for (const part of Array.isArray(value) ? value : [value]) qs.append(key, String(part))
    }
    const url = root + path + (qs.toString() ? '?' + qs : '')
    const response = await fetch(url, { method, credentials: 'include' })
    const body = await response.json().catch(() => null)
    if (!response.ok || !body) {
      throw new ApiError(response.status, body?.error?.code ?? 'HTTP_ERROR',
        body?.error?.message ?? '无法读取接口响应')
    }
    return body as T
  }

  // 首次写入会建立访客 Cookie，串行提交以避免快速点击造成会话竞争。
  let writes = Promise.resolve()
  function setLiked(id: number, liked: boolean) {
    const result = writes.then(() => request<LikeResult>(
      '/memes/' + id + '/like', liked ? 'PUT' : 'DELETE'))
    writes = result.then(() => undefined, () => undefined)
    return result
  }

  return {
    list: (query: Search = {}) => request<Page>('/memes', 'GET', query),
    detail: (id: number) => request<Detail>('/memes/' + id),
    related: (id: number, query: Pagination = {}) =>
      request<Page>('/memes/' + id + '/related', 'GET', query),
    tags: () => request<Facets>('/tags'),
    series: () => request<Facets>('/series'),
    liked: (query: Pagination = {}) => request<Page>('/me/likes', 'GET', query),
    setLiked,
    image: (id: number, size: Size = 'original', download = false) =>
      root + '/memes/' + id + '/image?size=' + size + (download ? '&download=true' : ''),
  }
}
