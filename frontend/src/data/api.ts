// 和后端的唯一连接。所有页面共用这一个客户端，点赞、改资料这些写入才会排队，一个做完再做下一个。
// 地址是 /api/v1。开发时 Vite 把它转给 127.0.0.1:8000，见 vite.config.ts
import { ApiError, createNaiwa, type Category, type MediaRef, type Size } from '../../naiwa';

const siteKey = import.meta.env.SSR ? undefined : import.meta.env.VITE_TURNSTILE_SITE_KEY;
const client = createNaiwa('/api/v1', siteKey ? async action => {
  const { verify } = await import('./turnstile');
  return verify(siteKey, action);
} : undefined);

// 旧服务没有媒体版本。发现换图后，避免浏览器在同一文档里复用已解码的图片。
const replacements = new Map<number, number>();
export function markReplaced(id: number, since: number) {
  replacements.set(id, since);
}

export const api = {
  ...client,
  image(item: number | MediaRef, size: Size = 'original', download = false) {
    const url = client.image(item, size, download);
    if (download || (typeof item !== 'number' && item.media_revision)) return url;
    const version = replacements.get(typeof item === 'number' ? item : item.id);
    return version ? url + '&v=' + version : url;
  },
  cover(category: Category, index: number) {
    const id = category.covers[index];
    if (id) return api.image({ id, media_revision: category.cover_revisions?.[id] }, 320);
  },
};

export function isError(error: unknown, code: string): boolean {
  return error instanceof ApiError && error.code === code;
}

// 接口的 message 有的是写给开发者的，所以这里换成给访客看的话
const EXPLANATIONS: Record<string, string> = {
  CHALLENGE_FAILED: '验证没有完成，请重试',
  AUTH_REQUIRED: '登录已经过期，请重新登录',
  ACCOUNT_CHANGED: '登录账号已更换，请确认当前账号',
  INVALID_CREDENTIALS: '密码不对',
  INVALID_RECOVERY: '账号或恢复码不对',
  WEAK_PASSWORD: '这个密码太常见，请换一个更难猜的密码',
  LOGIN_NAME_TAKEN: '这个登录用户名已被使用，请换一个',
  INVALID_AVATAR: '这个头像不能用了，换一个试试',
  INVALID_ARGUMENT: '有的内容填得不对，检查一下再试',
  RATE_LIMITED: '试得太频繁了，过一分钟再来',
  TIMEOUT: '网络响应超时，请检查操作是否已生效',
  FORBIDDEN: '这个网址不能提交，请从档案馆的正式网址打开',
  NOT_FOUND: '没有找到，可能已经移走了',
};

/** 出错以后告诉访客的话 */
export function explain(error: unknown): string {
  if (!(error instanceof ApiError)) return '没有连上档案馆，看看网络再试一次';
  if (error.code === 'RATE_LIMITED' && error.retryAfter !== undefined) {
    return `试得太频繁了，请在 ${error.retryAfter} 秒后再试`;
  }
  return EXPLANATIONS[error.code] ?? '档案馆暂时打不开，过一会儿再试';
}
