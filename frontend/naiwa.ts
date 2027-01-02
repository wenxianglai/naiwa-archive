// 浏览器端示例，无框架依赖。前端可以复制本文件并按需改造。
// 保留旧的四字段类型，供本地缓存和点赞更新使用。
export type Meme = {
  id: number
  tag: string[]
  series: string | null
  likes: number
}
export type MediaType = 'static' | 'gif'
// 旧服务和浏览器缓存没有这些字段，沿用静态图片的显示方式。
export type MediaInfo = {
  media_revision?: string
  media_type?: MediaType
  animated?: boolean
  frame_count?: number
  duration_ms?: number | null
}
export type MemeResponse = Meme & MediaInfo & {
  name: string | null
  width: number
  height: number
  created_at: string // ISO 8601 UTC
}
export type MediaRef = Pick<MemeResponse, 'id' | 'media_revision'>
export type Page = { data: MemeResponse[]; liked_ids: number[]; total: number; next_cursor: string | null }
export type ExploreNeighbors = { pairs: Record<string, number[]>; matched: number; total: number; ready_ids?: number[] | null }
export type Detail = { data: MemeResponse; liked_ids: number[] }
export type Facets = { data: { name: string; count: number }[] }
export type Category = {
  name: string
  count: number
  covers: number[]
  gif_ids?: number[]
  cover_revisions?: Record<string, string>
}
export type Categories = { tags: Category[]; series: Category[] }
export type LikeResult = { data: { id: number; liked: boolean; likes: number } }
export type Profile = {
  readonly id: number // 用户 ID
  username: string // 昵称，可以重名
  readonly login_name?: string | null // 登录用户名，设置后不能更改
  readonly display_name: string // 昵称#用户 ID
  avatar_id: number | null
  custom_avatar?: string | null
}
export type Me = { data: Profile }
export type WithRecovery = Me & { recovery_code: string }
export type AvatarList = { data: { id: number; name: string }[]; allow_custom_avatar?: boolean }
export type Registration = { username: string; login_name?: string; password: string; avatar_id?: number | null }
export type UpdateProfile = { username?: string; avatar_id?: number | null } | { login_name: string; current_password: string }
export type LoginAccount = string | number

function accountFields(account: LoginAccount) {
  return typeof account === 'number' ? { user_id: account } : { login_name: account }
}
export type Success = { ok: boolean }
export type Pagination = { limit?: number; cursor?: string | null }
/** 访客可能要写的搜索，最可能的在前 */
export type Suggestions = { data: string[] }
export type Search = Pagination & {
  media_type?: MediaType
  q?: string
  /** 模型查询原文。text 模式不调用模型，hybrid 省略时使用 q。 */
  ask?: string
  mode?: 'legacy' | 'text' | 'hybrid'
  tag?: string[]
  tag_mode?: 'all' | 'any'
  exclude_tag?: string[]
  series?: string | null
  min_likes?: number
  max_likes?: number
  /** 北京时间的收录日期，格式为 YYYY-MM-DD，含起止日。 */
  added_after?: string
  added_before?: string
  sort?: 'newest' | 'oldest' | 'likes' | 'relevance'
}
export type Size = 320 | 640 | 'original'
export class ApiError extends Error {
  status: number
  code: string
  /** 接口要求等待的秒数 */
  retryAfter?: number
  targetId?: number
  constructor(status: number, code: string, message: string, retryAfter?: number, targetId?: number) {
    super(message)
    this.status = status
    this.code = code
    this.retryAfter = retryAfter
    this.targetId = targetId
  }
}

const REQUEST_TIMEOUT = 15_000

export function createNaiwa(
  base = '/api/v1',
  challenge?: (action: string) => Promise<string>,
  { mediaRevisions = true }: { mediaRevisions?: boolean } = {},
) {
  const root = base.replace(/\/+$/, '')
  async function request<T>(
    path: string, method = 'GET', params: Search = {}, payload?: object | Blob | Uint8Array,
    headers?: Record<string, string>,
  ): Promise<T> {
    const qs = new URLSearchParams()
    for (const [key, value] of Object.entries(params)) {
      if (value == null || value === '') continue
      for (const part of Array.isArray(value) ? value : [value]) qs.append(key, String(part))
    }
    const url = root + path + (qs.toString() ? '?' + qs : '')
    const action = path.match(/^\/auth\/(login|register|reset-password)$/)?.[1]
    const proof = action && challenge ? await challenge(action) : undefined
    const controller = new AbortController()
    const isBinary = payload instanceof Blob || payload instanceof Uint8Array
    async function send(): Promise<T> {
      const response = await fetch(url, {
        method, credentials: 'include', signal: controller.signal,
        ...(payload
          ? isBinary
            ? { headers: { 'Content-Type': 'application/octet-stream' }, body: payload as BodyInit }
            : { headers: { 'Content-Type': 'application/json', ...(proof ? {'X-Turnstile-Token': proof} : {}) }, body: JSON.stringify(payload) }
          : { headers }),
      })
      const body = await response.json().catch(() => null)
      if (!response.ok || !body) {
        const delay = response.headers.get('Retry-After')
        const seconds = delay && /^\d+$/.test(delay) ? Number(delay) : undefined
        throw new ApiError(response.status, body?.error?.code ?? 'HTTP_ERROR',
          body?.error?.message ?? '无法读取接口响应', Number.isSafeInteger(seconds) ? seconds : undefined, body?.error?.target_id)
      }
      return body as T
    }

    // 读完响应才算结束。即使中止后没有回音，也要让排队的下一次写入继续。
    let timer: ReturnType<typeof setTimeout> | undefined
    const timeout = new Promise<never>((_, reject) => {
      timer = setTimeout(() => {
        reject(new ApiError(0, 'TIMEOUT', '请求超时'))
        controller.abort()
      }, REQUEST_TIMEOUT)
    })
    try {
      return await Promise.race([send(), timeout])
    } finally {
      clearTimeout(timer)
    }
  }

  // 只在读取图片信息时请求版本。旧服务忽略此头，图片仍沿用原来的地址。
  function media<T>(path: string, query: Search = {}) {
    const headers = mediaRevisions ? { 'X-Naiwa-Media-Revision': '1' } : undefined
    return request<T>(path, 'GET', query, undefined, headers)
  }

  // 同一实例串行写入。另一个标签页也能换账号，所以发出前再检查一次。
  let writes = Promise.resolve()
  let session = 0
  function write<T>(path: string, method: string, payload?: object | Blob | Uint8Array, kind: 'member' | 'auth' | 'signout' = 'member') {
    const owner = session
    const result = writes.then(async () => {
      if (kind !== 'auth' && owner !== session) throw new ApiError(0, 'ACCOUNT_CHANGED', '登录账号已更换')
      try {
        return await request<T>(path, method, {}, payload)
      } finally {
        // 下一项可能在页面更新账号之前发出。登录、退出等操作即使超时，Cookie 也可能已改变。
        if (kind !== 'member') session++
      }
    })
    writes = result.then(() => undefined, () => undefined)
    return result
  }

  return {
    /** 已确认切换账号，跳过前一个账号还在排队的操作。登录、注册、找回密码仍按原顺序执行。 */
    discardPendingMemberWrites() { session++ },
    register: (fields: Registration) => write<WithRecovery>('/auth/register', 'POST', fields, 'auth'),
    login: (account: LoginAccount, password: string) =>
      write<Me>('/auth/login', 'POST', {...accountFields(account), password}, 'auth'),
    logout: () => write<Success>('/auth/logout', 'POST', undefined, 'signout'),
    logoutAll: () => write<Success>('/me/logout-all', 'POST', undefined, 'signout'),
    me: () => request<Me>('/me'),
    updateProfile: (fields: UpdateProfile) => write<Me>('/me', 'PATCH', fields),
    uploadAvatar: (file: Blob | Uint8Array) => write<Me>('/me/avatar', 'PUT', file),
    myAvatarImage: (version?: string | null) =>
      root + '/me/avatar' + (version ? '?v=' + encodeURIComponent(version) : ''),
    changePassword: (current_password: string, new_password: string) =>
      write<Success>('/me/password', 'PUT', {current_password, new_password}, 'signout'),
    renewRecoveryCode: (current_password: string) =>
      write<WithRecovery>('/me/recovery-code', 'POST', {current_password}),
    resetPassword: (account: LoginAccount, recovery_code: string, new_password: string) =>
      write<WithRecovery>('/auth/reset-password', 'POST', {...accountFields(account), recovery_code, new_password}, 'auth'),
    deleteAccount: (current_password: string) => write<Success>('/me', 'DELETE', {current_password}, 'signout'),
    avatars: () => request<AvatarList>('/avatars'),
    avatarImage: (id: number) => root + '/avatars/' + id + '/image',
    list: (query: Search = {}) => media<Page>('/memes', query),
    exploreNeighbors: () => request<ExploreNeighbors>('/explore-neighbors'),
    detail: (id: number) => media<Detail>('/memes/' + id),
    related: (id: number, query: Pagination = {}) =>
      media<Page>('/memes/' + id + '/related', query),
    /** 边打字边猜。q 可以是没打完的词或拼音 */
    suggestions: (q: string) => request<Suggestions>('/suggestions', 'GET', { q }),
    tags: () => request<Facets>('/tags'),
    series: () => request<Facets>('/series'),
    categories: () => media<Categories>('/categories'),
    liked: (query: Pagination = {}) => media<Page>('/me/likes', query),
    setLiked: (id: number, liked: boolean) =>
      write<LikeResult>('/memes/' + id + '/like', liked ? 'PUT' : 'DELETE'),
    /** 显示和下载时传入整条记录，确保版本和格式来自同一次回答。只传编号仍可使用旧地址。 */
    image: (item: number | MediaRef, size: Size = 'original', download = false) => {
      const { id, media_revision } = typeof item === 'number' ? { id: item } : item
      const url = root + '/memes/' + id + '/image?size=' + size + (download ? '&download=true' : '')
      return media_revision ? url + '&revision=' + encodeURIComponent(media_revision) : url
    },
  }
}
