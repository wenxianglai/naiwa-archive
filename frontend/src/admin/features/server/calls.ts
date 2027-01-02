// 网站接口：叫什么，怎样测，怎样才算正常。
// tests/test_checks.py 会对照 docs/openapi.json，网站多了接口，这里也要加上。
import type { Answer } from '../../data/api';
import { createSavedStore } from '../../data/savedStore';
import type { State } from './Mark';

export interface Call {
  /** 用测试账号测的接口，backend/admin/checks.py 里也是这个名字 */
  readonly id: string;
  readonly group: '图片' | '点赞' | '账号';
  readonly name: string;
  readonly method: 'GET' | 'POST' | 'PUT' | 'PATCH' | 'DELETE';
  readonly path: string;
  /** 只读，但是要登录 */
  readonly needsLogin?: boolean;
  /** 测完以后给用户看什么：几张图片、选着的那一张、几个头像、一个头像，或者每个名字有几张图片 */
  readonly shows?: 'pictures' | 'picture' | 'faces' | 'face' | 'counts' | 'words';
}

export const CALLS: readonly Call[] = [
  { id: 'list', group: '图片', name: '浏览和搜索', method: 'GET', path: '/memes', shows: 'pictures' },
  { id: 'exploreNeighbors', group: '图片', name: '探索页相似图片', method: 'GET', path: '/explore-neighbors' },
  { id: 'suggestions', group: '图片', name: '搜索提示', method: 'GET', path: '/suggestions', shows: 'words' },
  { id: 'one', group: '图片', name: '单张奶蛙', method: 'GET', path: '/memes/{id}', shows: 'picture' },
  { id: 'image', group: '图片', name: '图片文件', method: 'GET', path: '/memes/{id}/image', shows: 'picture' },
  { id: 'related', group: '图片', name: '相关奶蛙', method: 'GET', path: '/memes/{id}/related', shows: 'pictures' },
  { id: 'people', group: '图片', name: '投稿人和公开点赞', method: 'GET', path: '/memes/{id}/people' },
  { id: 'comments', group: '图片', name: '评论和回复', method: 'GET', path: '/memes/{id}/comments' },
  { id: 'comment', group: '图片', name: '提交评论', method: 'POST', path: '/memes/{id}/comments' },
  { id: 'comment_avatar', group: '图片', name: '评论作者头像', method: 'GET', path: '/comments/{id}/avatar' },
  { id: 'comment_vote', group: '图片', name: '拒绝待审投票', method: 'PUT', path: '/comments/{id}/vote' },
  { id: 'comment_delete', group: '图片', name: '删除本人评论', method: 'DELETE', path: '/comments/{id}' },
  { id: 'tags', group: '图片', name: '标签', method: 'GET', path: '/tags', shows: 'counts' },
  { id: 'series', group: '图片', name: '合集', method: 'GET', path: '/series', shows: 'counts' },
  { id: 'categories', group: '图片', name: '分类和封面', method: 'GET', path: '/categories' },
  { id: 'like', group: '点赞', name: '点赞', method: 'PUT', path: '/memes/{id}/like', shows: 'picture' },
  { id: 'unlike', group: '点赞', name: '取消点赞', method: 'DELETE', path: '/memes/{id}/like', shows: 'picture' },
  { id: 'likes', group: '点赞', name: '已点赞', method: 'GET', path: '/me/likes', needsLogin: true, shows: 'pictures' },
  { id: 'register', group: '账号', name: '注册', method: 'POST', path: '/auth/register', shows: 'face' },
  { id: 'login', group: '账号', name: '登录', method: 'POST', path: '/auth/login', shows: 'face' },
  { id: 'logout', group: '账号', name: '退出', method: 'POST', path: '/auth/logout' },
  { id: 'logoutAll', group: '账号', name: '退出所有设备', method: 'POST', path: '/me/logout-all' },
  { id: 'reset', group: '账号', name: '重置密码', method: 'POST', path: '/auth/reset-password' },
  { id: 'me', group: '账号', name: '当前账号', method: 'GET', path: '/me', needsLogin: true, shows: 'face' },
  { id: 'public_profile', group: '账号', name: '公开主页', method: 'GET', path: '/users/{id}' },
  { id: 'public_avatar', group: '账号', name: '公开头像', method: 'GET', path: '/users/{id}/avatar' },
  { id: 'edit', group: '账号', name: '改资料', method: 'PATCH', path: '/me', shows: 'face' },
  { id: 'upload_avatar', group: '账号', name: '上传头像', method: 'PUT', path: '/me/avatar', shows: 'face' },
  { id: 'my_avatar', group: '账号', name: '自定义头像', method: 'GET', path: '/me/avatar', needsLogin: true, shows: 'face' },
  { id: 'submissions', group: '账号', name: '我的投稿', method: 'GET', path: '/me/submissions', needsLogin: true },
  { id: 'notifications', group: '账号', name: '我的消息', method: 'GET', path: '/me/notifications', needsLogin: true },
  { id: 'read_notifications', group: '账号', name: '标记消息已读', method: 'POST', path: '/me/notifications/read' },
  { id: 'submit', group: '账号', name: '拒绝无效投稿', method: 'POST', path: '/me/submissions' },
  { id: 'password', group: '账号', name: '改密码', method: 'PUT', path: '/me/password' },
  { id: 'recovery', group: '账号', name: '换恢复码', method: 'POST', path: '/me/recovery-code' },
  { id: 'remove', group: '账号', name: '注销', method: 'DELETE', path: '/me' },
  { id: 'avatars', group: '账号', name: '官方头像', method: 'GET', path: '/avatars', shows: 'faces' },
  { id: 'avatar', group: '账号', name: '头像图片', method: 'GET', path: '/avatars/{id}/image', shows: 'face' },
];

/** 请求里能换的东西 */
export interface Options {
  /** 图片的编号 */
  readonly picture: number;
  /** 官方头像的编号，一个也没有时是 null */
  readonly avatar: number | null;
  readonly size: 320 | 640 | 'original';
  readonly sort: 'newest' | 'oldest' | 'likes';
}

export function pathOf({ id, path }: Call, { picture, avatar, size, sort }: Options): string {
  if (path.startsWith('/users/')) return path.replace('{id}', '1');
  const address = path.replace('{id}', String(id === 'avatar' ? avatar : picture));
  if (id === 'list') return `${address}?sort=${sort}`;
  if (id === 'suggestions') return `${address}?q=hao`;
  return id === 'image' ? `${address}?size=${size}` : address;
}

/** 怎样测：当作没有登录的访客，用一个测试账号，或者不测。writes 是能不能测会改数据的接口 */
export function wayOf(call: Call, writes: boolean, avatar: number | null): 'visitor' | 'account' | 'never' {
  if (call.id === 'avatar' && avatar === null) return 'never';
  if (call.method === 'GET' && !(call.needsLogin && writes)) return 'visitor';
  return writes ? 'account' : 'never';
}

const SLOW = 500; // 毫秒

/** 测过一次 */
export interface Run {
  /** 0 是没有回答 */
  readonly code: number;
  readonly ms: number;
}

/** 没有登录的访客看要登录的东西，回答 401 才是对的 */
export function isFine(call: Call, { code }: Run, writes: boolean) {
  if (call.id === 'submit') return code === 422;
  if (call.id === 'comment_vote') return code === 404;
  if (code === 404 && (call.path.startsWith('/users/') || call.id === 'comment_avatar')) return true;
  return code === (call.needsLogin && !writes ? 401 : 200);
}

export function stateOf(call: Call, run: Run | undefined, writes: boolean): State {
  if (!run) return 'skip';
  if (!isFine(call, run, writes)) return 'down';
  return run.ms > SLOW ? 'slow' : 'ok';
}

export const codeText = ({ code }: Run) => (code === 0 ? '连不上' : String(code));

/** 为什么没有成功 */
export function reasonOf(path: string, { code, ms, body }: Answer): string {
  if (code === 0) return ms < 1000 ? '网站没有回答就断开了' : `等了 ${Math.round(ms / 1000)} 秒，网站没有回答`;
  if (code === 429) return '请求过于频繁，请稍后重试';
  if (code === 403) return '请求被拒绝，请检查访问策略';
  if (code === 503) return '服务暂不可用，请检查系统状态';
  if (code === 404 && path.startsWith('/memes/')) {
    return '网站找不到这张图片。它可能刚刚下架了，文件不见了，或者网站用的是另一个图库';
  }
  const { error } = (body ?? {}) as { readonly error?: { readonly message?: string } };
  return error?.message ?? '接口返回异常，请查看服务日志';
}

/** 画成柱子有多长。most 是最慢的那一次，没有回答的总是最长 */
export const shareOf = ({ code, ms }: Run, most: number) => (code === 0 ? '100%' : `${Math.max(3, (ms / most) * 100)}%`);

/** 正常的里面最慢的用了几毫秒 */
export const slowestOf = (runs: readonly Run[]) => Math.max(1, ...runs.filter(({ code }) => code > 0).map(({ ms }) => ms));

export const KEPT_RUNS = 20;

interface Tests {
  /** 每个接口最近的 20 次，新的在最后 */
  readonly runs: Readonly<Partial<Record<string, readonly Run[]>>>;
}

const isRun = (run: Partial<Run> | null) => typeof run?.code === 'number' && typeof run.ms === 'number';

/** 测过的结果只留在这个浏览器里 */
export const tests = createSavedStore<Tests>('naiwa-admin-tests', (saved) => {
  const { runs } = (saved ?? {}) as { readonly runs?: object };
  const lists = Object.entries(runs ?? {}).filter(([, list]) => Array.isArray(list));
  return {
    runs: Object.fromEntries(lists.map(([id, list]) => [id, list.filter(isRun)])),
  };
});

export function saveRuns(answers: Readonly<Record<string, Answer>>): void {
  tests.update(({ runs }) => {
    const added = Object.entries(answers).map(([id, { code, ms }]) => {
      const run: Run = { code, ms };
      return [id, [...(runs[id] ?? []), run].slice(-KEPT_RUNS)] as const;
    });
    return { runs: { ...runs, ...Object.fromEntries(added) } };
  });
}
