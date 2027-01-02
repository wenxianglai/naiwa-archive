// 后台的所有请求都在这里。接口在 backend/admin/ 的 server.py、manage.py、dashboard.py、inbox.py 和 checks.py。
// 地址都是相对的，因为后台有时在 / 下面，有时在 /admin/ 下面。

export interface Labels {
  /** null 是没有名称 */
  readonly name: string | null;
  readonly tag: readonly string[];
  /** null 是没有合集 */
  readonly series: string | null;
}

export interface Picture extends Labels {
  readonly id: number;
  readonly contributor_id: number | null;
  /** 图库列表附带投稿人的当前昵称 */
  readonly contributor_name?: string | null;
  readonly likes: number;
  readonly width: number;
  readonly height: number;
  readonly digest: string;
  /** 已下架。图库从来不真的删除图片 */
  readonly deleted: boolean;
  readonly filename: string;
  readonly bytes: number;
  readonly created_at: string;
}

export type Kind = 'tag' | 'series';

interface Name {
  readonly name: string;
  /** 有几张图片在用，包括下架的 */
  readonly count: number;
}

/** 图库里所有的标签和合集 */
export type Names = Readonly<Record<Kind, readonly Name[]>>;

export interface CategoryMerge {
  kind: Kind;
  source: string;
  target: string;
  pictures?: Pick<Picture, 'id' | 'digest' | 'name' | 'tag'>[];
}
export interface MergePreview {
  revision: string;
  overlap: number;
  items: { id: number; name: string | null; deleted: boolean; merged: boolean }[];
}

export type EntryState = 'waiting' | 'accepted' | 'rejected';

export type RestoreIssue = 'watermark' | 'unclear';

export interface RestoreResult {
  readonly residual_watermark?: boolean;
  readonly unchanged?: boolean;
  readonly issues: readonly RestoreIssue[];
  readonly restored: string | null;
}

export type RestoreStage = 'loading' | 'detecting' | 'enhancing' | 'saving';

export type RestoreScene = 'keep' | 'erase' | 'enhance' | 'both' | 'failed';

export interface RestoreOutcome {
  readonly name: string;
  readonly scene: RestoreScene;
}

export interface RestoreJob {
  readonly id: string;
  readonly state: 'idle' | 'running' | 'stopping' | 'stopped' | 'done' | 'failed';
  readonly total: number;
  readonly completed: number;
  readonly failed: number;
  readonly current: string | null;
  readonly stage?: RestoreStage | null;
  readonly stage_progress?: number;
  readonly last?: RestoreOutcome | null;
  readonly counts: Readonly<Record<'keep' | 'erase' | 'enhance' | 'both', number>>;
  readonly error: string | null;
}

/** 模型怎么看一张图片，和它选的合集和标签。它不起名称。 */
export interface Opinion extends Omit<Labels, 'name'> {
  /** 是不是奶蛙，unsure 是说不准 */
  readonly answer: 'yes' | 'no' | 'unsure';
}

/** 从模型电脑回传的建议，独立于本地审核模型的判断。 */
export interface ModelSuggestion extends Opinion {
  readonly name: string | null;
  readonly version: string;
}

export interface Inbox {
  readonly folder: string;
  readonly pictures: Entry[];
  readonly accepted_total?: number;
  readonly focus_accepted?: boolean;
  readonly allow_local_analysis?: boolean;
  readonly light?: boolean;
  readonly inbox_revision?: string;
}

export interface Analysis {
  readonly status: 'ready' | 'pending' | 'unavailable';
  readonly model?: Opinion | null;
  readonly similar?: number | null;
  readonly twin?: string | null;
  readonly indexing?: boolean;
  readonly message?: string;
}

export interface ModelReview {
  readonly operator: boolean;
  readonly connected: boolean;
  readonly inbox_revision?: string;
  readonly jobs: Readonly<Record<string, 'queued' | 'running' | 'failed'>>;
  readonly results: Readonly<Record<string, ModelSuggestion>>;
}

/** inbox/ 里的一张图片 */
export interface Entry {
  readonly digest: string;
  readonly name: string;
  readonly source_title?: string;
  readonly bytes: number;
  readonly state: EntryState;
  readonly width?: number;
  readonly height?: number;
  readonly imported_at?: number;
  /** 为什么退回 */
  readonly reason: string | null;
  /** 通过以后的编号 */
  readonly meme: number | null;
  /** 通过以后，图库里的名称 */
  readonly title: string | null;
  /** 馆里很像的那张图片的编号 */
  readonly similar: number | null;
  /** 也在等审核、和它很像的那张图片的 digest。馆里有很像的一张时，就没有 */
  readonly twin: string | null;
  /** 模型还没有看过，或者已经通过了，就没有 */
  readonly model?: Opinion | null;
  readonly suggestion?: ModelSuggestion | null;
  readonly draft?: Partial<Labels>;
  /** 模型已有建议，仍在比对其余图片。 */
  readonly indexing?: boolean;
  readonly restore_issues?: readonly RestoreIssue[];
  readonly restored?: string;
}

/** 放进 inbox/ 的结果。本来就有的什么也不放，added 是 false，state 说它在哪里 */
export interface AddedEntry {
  readonly digest: string;
  readonly state: EntryState;
  readonly added: boolean;
  /** 只有本次新加入的图片才有撤销凭据 */
  readonly undo_token?: string;
  /** 馆里已经有的，才有编号和有没有下架 */
  readonly meme?: number;
  readonly deleted?: boolean;
}

export interface InboxScan {
  readonly version: string | null;
  readonly unavailable?: boolean;
  readonly answers: Readonly<Record<string, Opinion['answer']>>;
}

export interface CrawlStatus {
  readonly running: boolean;
  readonly message: string;
  readonly ready: number;
  readonly pending: number;
  readonly failed: number;
  readonly duplicate: number;
  readonly small: number;
  readonly unsupported: number;
  readonly issue: string;
}

export interface LargerCandidate {
  readonly state: 'larger';
  readonly width: number;
  readonly height: number;
  readonly existing: { digest: string; width: number; height: number };
}

export interface DownloadItem {
  readonly web?: boolean;
  readonly credit?: string;
  readonly width: number;
  readonly height: number;
  readonly related: boolean;
  readonly page: string;
  readonly token: string;
  readonly title: string;
  readonly bytes: number;
}

export interface Day {
  readonly date: string;
  readonly likes: number;
  readonly pictures: number;
  readonly users: number;
}

export interface Overview {
  /** 14 天，今天在最后 */
  readonly days: readonly Day[];
  readonly totals: { readonly pictures: number; readonly likes: number; readonly users: number };
  readonly users_this_month: number;
  readonly popular: readonly Picture[];
  readonly changes: readonly {
    readonly id: number;
    readonly name: string | null;
    readonly action: 'added' | 'removed';
    readonly at: string;
  }[];
}

export type AccountFeature = 'comment' | 'submit' | 'like' | 'save' | 'name' | 'avatar' | 'ban';

export interface AccountEvent {
  readonly kind: 'comment' | 'like' | 'submit';
  readonly id: number;
  readonly picture: number | null;
  readonly at: string;
  readonly title: string | null;
  readonly status: 'pending' | 'approved' | 'accepted' | 'rejected' | null;
}

export interface User {
  readonly restrictions: readonly AccountFeature[];
  readonly has_custom_avatar: boolean;
  readonly id: number;
  readonly username: string;
  readonly avatar_id: number | null;
  readonly likes: number;
  readonly created_at: string;
  readonly last_login_at: string | null;
}

/** 动态统计里的用户行为，正式图库的投稿由审核页单独处理。 */
export interface Action {
  readonly user: number;
  readonly picture: number;
  readonly kind: 'like' | 'comment' | 'save' | 'submit';
  readonly at: string;
}

export interface OfficialAvatar {
  readonly id: number;
  readonly name: string;
  /** 停用的不能再选，已经选了的人还留着 */
  readonly active: boolean;
}

/** 服务器页测的网站 */
export interface Website {
  /** 例如 127.0.0.1:8000 */
  readonly website: string;
  /** 那里有没有网站在运行 */
  readonly running: boolean;
  /** 能不能测会改数据的接口。只有示例图库可以 */
  readonly writes: boolean;
}

export interface Health extends Website {
  readonly environment: 'Production' | 'Staging' | 'Local' | 'Demo';
  readonly checked_at: string;
  readonly deployed_at: string | null;
  readonly commit: string | null;
  readonly checks: readonly {
    name: string;
    state: 'ok' | 'slow' | 'down' | 'skip';
    detail: string;
    ms: number | null;
  }[];
}

/** 网站的一个接口回答了什么 */
export interface Answer {
  /** 0 是没有回答。网站回答了 200，内容却和约定的不一样时，是 502 */
  readonly code: number;
  readonly ms: number;
  /** 回答不是 JSON 时是 null，例如一张图片 */
  readonly body: unknown;
}

/** 网站的搜索和相关奶蛙给的一页图片 */
export interface FoundPage {
  readonly data: readonly { readonly id: number }[];
  readonly total: number;
  readonly next_cursor: string | null;
}

export type ImportStep = 'hash' | 'lookup' | 'decode' | 'previews' | 'lock' | 'labels' | 'files' | 'commit';

/** 在一个临时图库里试着收录，测出来的结果 */
export interface ImportTest {
  readonly checks: Readonly<Record<'disk' | 'duplicate' | 'previews' | 'undone', boolean>>;
  /** 最新的几张图片里，原图不见了或者坏了的编号 */
  readonly damaged: readonly number[];
  /** 收录一张图片时，每一步用了几毫秒 */
  readonly steps: Readonly<Record<ImportStep, number>>;
}

/** 连不上后台。一件一件地做很多事时，遇到它就先停下，后面的也不会成功 */
export class NoConnection extends Error {}

/** 选好以后又改过或者移走了的文件，浏览器读不了。这时请求也会失败，看起来和连不上后台一样 */
export async function checkReadable(file: Blob): Promise<void> {
  await file
    .slice(0, 1)
    .arrayBuffer()
    .catch(() => {
      throw new Error('读不了这个文件，它可能改过或者移走了');
    });
}

/** 发一个请求。没有成功时，错误的 message 可以直接给用户看 */
async function send(path: string, { headers, ...options }: RequestInit = {}): Promise<Response> {
  let response: Response;
  try {
    // 没有 X-Naiwa-Admin 的写入会被拒绝，别的网站就不能替你操作
    response = await fetch(path, { ...options, headers: { 'X-Naiwa-Admin': '1', ...headers } });
  } catch {
    if (options.body instanceof Blob) await checkReadable(options.body);
    throw new NoConnection('连不上后台，请检查网络或重新登录');
  }
  if (response.ok) return response;
  const answer = (await response.json().catch(() => null)) as { detail?: unknown } | null;
  if (typeof answer?.detail === 'string') throw new Error(answer.detail);
  // 后台的 404 都写着 detail，没有写的就是别的后端，例如 Mock API
  if (response.status === 404) throw new Error('找不到后台接口，请确认后台版本和访问地址');
  throw new Error('没有成功，请刷新页面再试');
}

export async function request<Answer>(path: string, options?: RequestInit): Promise<Answer> {
  return (await send(path, options)).json() as Promise<Answer>;
}

/** 概览的各部分独立重试，超时只取消本次读取。 */
async function overviewRequest<T>(path: string, controller = new AbortController()): Promise<T> {
  const timer = window.setTimeout(() => controller.abort(), 15000);
  try {
    return await request<T>(path, { signal: controller.signal });
  } catch (error) {
    if (controller.signal.aborted) throw new Error('读取超时，请重试');
    throw error;
  } finally {
    window.clearTimeout(timer);
  }
}

export interface InboxPreview {
  readonly folder: string;
  readonly total: number;
  readonly pictures: readonly (Pick<Entry, 'digest' | 'name'> & { similar?: number | null })[];
}

export const json = (method: string, data: unknown): RequestInit => ({
  method,
  body: JSON.stringify(data),
  headers: { 'Content-Type': 'application/json' },
});

/** 文件的内容直接当请求的正文 */
const raw = (method: string, file: Blob, headers?: Record<string, string>): RequestInit => ({
  method,
  body: file,
  headers: { 'Content-Type': 'application/octet-stream', ...headers },
});

export const labelsOf = ({ name, tag, series }: Labels): Labels => ({ name, tag, series });

type Old = Pick<Picture, 'id' | 'digest' | 'name' | 'tag' | 'series'>;

// 改一张图片时，要带上改之前的样子。别的窗口先改了，服务器就会拒绝
const before = (picture: Old) => ({ id: picture.id, digest: picture.digest, previous: labelsOf(picture) });

const changeMany = (action: string, pictures: readonly Old[], change?: object) =>
  request<unknown>('batch', json('POST', { action, rows: pictures.map(before), ...change }));

export type CommentStatus = 'pending' | 'approved' | 'rejected';
export type CommentDecision = 'approve' | 'reject' | 'delete';
export interface ReviewComment {
  readonly id: number;
  readonly picture: number;
  readonly name: string | null;
  readonly visible: boolean;
  readonly user_id: number;
  readonly username: string;
  readonly text: string;
  readonly created_at: string;
  readonly root_id: number | null;
  readonly context: string | null;
  readonly status: CommentStatus;
  readonly reason: string | null;
  readonly replies: number;
}

export interface CommentQueue {
  readonly count: number;
  readonly next_before: number | null;
  readonly items: ReviewComment[];
}

export interface PendingSubmission {
  readonly id: number;
  readonly user_id: number;
  readonly username: string;
  readonly digest: string;
  readonly width: number;
  readonly height: number;
  readonly created_at: string;
}

export interface CreditChange {
  readonly id: number;
  readonly digest: string;
  readonly previous: number | null;
  readonly contributor_id: number | null;
}

export interface LabelChange {
  readonly add: readonly string[];
  readonly remove: readonly string[];
  /** null 是不放进合集，undefined 是不改 */
  readonly series: string | null | undefined;
}

export const api = {
  /** 有几张图片等审核，用的是不是示例图库 */
  status: () => request<{ waiting: number; submissions: number; comments: number; temporary: boolean; cloud?: boolean }>('status'),
  overview: () => overviewRequest<Overview>('overview'),
  async inboxPreview(controller: AbortController): Promise<InboxPreview> {
    const data = await overviewRequest<InboxPreview | { folder: string; pictures: Entry[] }>(
      'inbox?preview=waiting', controller,
    );
    if ('total' in data) return data;
    // 已经在运行的旧后台忽略查询参数，仍然返回完整审核列表。
    const waiting = data.pictures.filter((entry) => entry.state === 'waiting');
    return { folder: data.folder, total: waiting.length, pictures: waiting.slice(0, 8) };
  },
  previewMatches: (controller: AbortController) => overviewRequest<InboxPreview>('inbox?preview=similar', controller),

  /** 所有图片，下架的排在后面 */
  async pictures(): Promise<readonly Picture[]> {
    const { items, trash } = await request<Record<'items' | 'trash', Picture[]>>('library');
    return [...items, ...trash];
  },
  saveLabels: (picture: Picture, labels: Labels) =>
    request<Picture>(
      `library/${picture.id}`,
      json('PUT', { digest: picture.digest, previous: labelsOf(picture), metadata: labels }),
    ),
  takeDown: (pictures: readonly Old[]) => changeMany('trash', pictures),
  putUp: (pictures: readonly Old[]) => changeMany('restore', pictures),
  setContributors: (rows: readonly CreditChange[]) =>
    request<{ count: number }>('batch/contributors', json('POST', { rows })),
  /** 一次改很多张展示中的图片。有一张已经被别的窗口改过，就一张也不改 */
  changeLabels: (pictures: readonly Old[], change: LabelChange) => changeMany('edit', pictures, change),
  /** 给每张图片自己的合集和标签，名称不变。labels 和 pictures 的顺序一样。有一张已经被别的窗口改过，就一张也不改 */
  giveLabels(pictures: readonly Old[], labels: readonly Labels[]) {
    const rows = pictures.map((picture, index) => ({ ...before(picture), labels: labelsOf(labels[index]) }));
    return request<unknown>('batch', json('POST', { action: 'label', rows }));
  },

  /** 原图的文件 */
  original: async (picture: Picture) => (await send(imageOf(picture.id, 'original', picture.digest))).blob(),
  restore: (source: Entry | Picture) =>
    request<RestoreResult>(
      'id' in source ? `library/${source.id}/restore?digest=${source.digest}` : `inbox/${source.digest}/restore`,
      { method: 'POST' },
    ),
  restored: async (picture: Picture, restored: string) => (await send(restoredImageOf(picture.digest, restored))).blob(),
  /** 换掉原图，别的都不变。返回换好的图片 */
  replaceOriginal: (picture: Picture, file: Blob, restored?: string) =>
    request<Picture>(
      `library/${picture.id}/image${restored ? `?restored=${restored}` : ''}`,
      raw('PUT', file, { 'X-Previous-Digest': picture.digest }),
    ),

  modelReview: (signal: AbortSignal) => request<ModelReview>('model-review', { signal, cache: 'no-store' }),
  startModelReview: (digests: readonly string[]) =>
    request<{ queued: number }>('model-review/start', json('POST', { digests })),

  /** 检查一个文件能不能收录。馆里已经有的，返回的 existing 是那张图片 */
  inspect: (file: File) => request<{ digest: string; existing?: Picture }>('inspect', raw('POST', file)),

  /** 新后台按页提供已通过的图片。旧后台没有 accepted_total，仍在浏览器里分页。 */
  inbox(signal?: AbortSignal, focus = '') {
    const params = new URLSearchParams({ review: 'true' });
    if (focus) params.set('focus', focus);
    return request<Inbox>('inbox?' + params, { signal });
  },
  acceptedPage(page: number, query: string, focus: string, signal: AbortSignal) {
    const params = new URLSearchParams({ accepted_page: String(page) });
    if (query) params.set('q', query);
    if (focus) params.set('focus', focus);
    return request<{ pictures: Entry[]; offset: number; total: number; accepted_total: number }>(
      'inbox?' + params, { signal },
    );
  },
  submissions: () => request<{ manual: boolean; count: number; items: PendingSubmission[] }>('submissions'),
  comments(status: CommentStatus, picture?: number, before?: number) {
    const params = new URLSearchParams({ status });
    if (picture) params.set('picture', String(picture));
    if (before) params.set('before', String(before));
    return request<CommentQueue>('comments?' + params);
  },
  moderate: (row: ReviewComment, action: CommentDecision, reason?: string) =>
    request<{ count: number }>(`comments/${row.id}/review`, json('POST', {
      action, previous: row.status, replies: row.replies, reason,
    })),
  scanSubmission: (row: PendingSubmission) =>
    request<{ issues: readonly RestoreIssue[] }>(
      `submissions/${row.id}/scan?digest=${encodeURIComponent(row.digest)}`, { method: 'POST' },
    ),
  reviewSubmission: (row: PendingSubmission, decision: { metadata: Labels } | { reason: string }) =>
    request<{ status: 'accepted' | 'rejected'; meme_id: number | null }>(
      `submissions/${row.id}/review`, json('POST', { digest: row.digest, ...decision }),
    ),
  analyze: (digest: string, signal: AbortSignal) =>
    request<Analysis>(`inbox/${digest}/analyze`, { method: 'POST', signal }),
  inboxScan: (signal: AbortSignal) => request<InboxScan>('inbox/scan', { signal, cache: 'no-store' }),
  restoreJob: () => request<RestoreJob>('inbox/restore-jobs'),
  startRestore: (digests: readonly string[]) =>
    request<RestoreJob>('inbox/restore-jobs', json('POST', { digests })),
  stopRestore: (id: string) => request<RestoreJob>(`inbox/restore-jobs/${id}/stop`, { method: 'POST' }),
  /** 把一个文件放进 inbox/，它就排进审核的队列 */
  async addToInbox(file: File, operationId: string, expectedDigest?: string): Promise<AddedEntry> {
    const params = new URLSearchParams({ name: file.name, operation_id: operationId });
    if (expectedDigest) params.set('expected_digest', expectedDigest);
    const response = await send(`inbox?${params}`, raw('POST', file));
    // 收到成功状态后连接仍可能中断。保留操作标识和清单，重试可取回撤销凭据。
    return response.json().catch(() => {
      throw new NoConnection('未收到完整的送审结果，请检查网络或重新登录后重试');
    });
  },
  crawlStatus: () => request<CrawlStatus>('inbox/crawl'),
  setCrawling: (start: boolean, newSites: boolean) => request<CrawlStatus>(
    start ? 'inbox/crawl' + (newSites ? '?new_sites=true' : '') : 'inbox/crawl/stop', json('POST', {}),
  ),
  previewDownloads: (query: {
    source: string; limit: number; min_short_edge: number; include_collections: boolean;
    catalog: string; offset: number;
  }) => request<{ items: readonly DownloadItem[]; total: number; warnings?: readonly string[] }>(
    'inbox/download/preview', json('POST', query),
  ),
  downloadToInbox: (token: string, choice?: { decision: 'keep' | 'skip'; existing: string }) =>
    request<AddedEntry | LargerCandidate>('inbox/download', json('POST', { token, ...choice })),
  /** 只拿走本批新加入且仍在待审的文件 */
  undoAdd: (tokens: ReadonlyMap<string, string>) =>
    request<{ removed: string[]; retry?: string[] }>('inbox/undo', json('POST', {
      digests: [...tokens.keys()], undo_tokens: Object.fromEntries(tokens),
    })),
  accept(entry: Entry, labels: Labels, review: 'bulk' | { restored?: string }) {
    const params = new URLSearchParams();
    if (review === 'bulk') {
      params.set('bulk', 'true');
      if (entry.indexing) params.set('expected_indexing', 'true');
      if (entry.similar != null) params.set('expected_similar', String(entry.similar));
      if (entry.twin) params.set('expected_twin', entry.twin);
    } else if (review.restored) params.set('restored', review.restored);
    const query = params.size ? '?' + params : '';
    return request<{ status: string; id: number }>(`inbox/${entry.digest}/accept${query}`, json('POST', labels));
  },
  reject: (entry: Entry, reason: string) => request<unknown>(`inbox/${entry.digest}`, json('PUT', { reason })),
  rejectAccepted: (entry: Entry, reason: string) =>
    request<unknown>(`inbox/${entry.digest}`, json('PUT', { reason, takedown: true })),
  rejectWaiting: (entry: Entry, reason: string) =>
    request<{ undo_token: string }>(`inbox/${entry.digest}`, json('PUT', { reason, waiting_only: true })),
  undoRejection: (digest: string, reason: string, token: string) =>
    request<unknown>(`inbox/${digest}`, json('PUT', { reason: null, expected_reason: reason, undo_token: token })),
  reopen: (entry: Entry) => request<unknown>(`inbox/${entry.digest}`, json('PUT', { reason: null })),

  previewCategory: (change: CategoryMerge) =>
    request<MergePreview>('vocabulary/merge/preview', json('POST', change)),
  mergeCategory: (change: CategoryMerge, revision: string) =>
    request<{ count: number; token: string }>('vocabulary/merge', json('POST', { ...change, revision })),
  undoCategory: (token: string) => request<unknown>('vocabulary/merge/undo', json('POST', { token })),
  names: () => request<Names>('vocabulary'),
  createName: (kind: Kind, name: string) => request<unknown>('vocabulary', json('POST', { kind, action: 'create', name })),
  rename: (kind: Kind, name: string, newName: string) =>
    request<unknown>('vocabulary', json('POST', { kind, action: 'rename', name, new_name: newName })),
  /** 还有图片在用的名字删不掉 */
  deleteName: (kind: Kind, name: string) => request<unknown>('vocabulary', json('POST', { kind, action: 'delete', name })),

  users: () => request<readonly User[]>('users'),
  accountEvents: (id: number, kind: AccountEvent['kind'] | 'all') =>
    request<readonly AccountEvent[]>(`users/${id}/activity?kind=${kind}`),
  restrict: (user: User, feature: AccountFeature, disabled: boolean) =>
    request<readonly AccountFeature[]>(`users/${user.id}/restrictions`,
      json('POST', { feature, disabled, previous: user.restrictions })),
  removeEvents: (id: number, rows: readonly AccountEvent[]) =>
    request<{ count: number }>(`users/${id}/activity/remove`, json('POST', {
      rows: rows.map(({ kind, id, at, status }) => ({ kind, id, at, status })),
    })),
  /** 这个用户最近点赞的三张图片的编号 */
  likedBy: (user: User) => request<readonly number[]>(`users/${user.id}/likes`),
  /** 近 12 周所有用户做的事，新的在最后 */
  activity: () => request<readonly Action[]>('activity'),

  health: () => request<Health>('checks/health'),
  website: () => request<Website>('checks'),
  /** 当作没有登录的访客，向网站的接口发一个 GET。path 例如 /memes/42 */
  call: (path: string) => request<Answer>(`checks/call?path=${encodeURIComponent(path)}`),
  /** find_similar.py 给这张图片存下的编号，最像的在前。还没有比较过时是空的 */
  similarTo: (picture: number) => request<readonly number[]>(`checks/similar?picture=${picture}`),
  /** 注册一个测试账号，把要用账号的接口都测一遍，再注销它。返回的名字就是 calls.ts 里的 id */
  callWithAccount: (picture: number, avatar: number | null) =>
    request<Readonly<Record<string, Answer>>>(
      `checks/account?picture=${picture}${avatar === null ? '' : `&avatar=${avatar}`}`,
      { method: 'POST' },
    ),
  testImport: () => request<ImportTest>('checks/import', { method: 'POST' }),

  avatars: () => request<readonly OfficialAvatar[]>('avatars'),
  addAvatar: (name: string, file: File) =>
    request<{ id: number }>(`avatars?name=${encodeURIComponent(name)}`, raw('POST', file)),
  setAvatarActive: (id: number, active: boolean) => request<unknown>(`avatars/${id}`, json('PUT', { active })),
};

/** 图片会换掉原图，所以地址里有 digest，不然浏览器会拿出原来的那张 */
export const imageOf = (id: number, size: 320 | 640 | 'original' = 320, digest = '') =>
  `library/${id}/image?size=${size}${digest && `&v=${digest}`}`;
export const waitingImageOf = (digest: string) => `inbox/${digest}/image`;
export const submissionImageOf = (id: number, thumbnail = false) =>
  `submissions/${id}/image${thumbnail ? '?thumbnail=true' : ''}`;
export const crawlThumbnail = (token: string) => `inbox/download/${token}/thumbnail`;
export const restoredImageOf = (digest: string, restored: string) => `restored/${digest}/${restored}`;
export const userAvatarOf = (id: number) => `users/${id}/avatar`;
export const avatarOf = (id: number) => `avatars/${id}/image`;
