// 访客：名字、头像和点过赞的图片。存在浏览器里，所以换了页面、刷新以后都还在。
// 接入 API 后，把这里的读和写换成接口
import { useSyncExternalStore } from 'react';

export type AccountId = 'demo' | 'new';

export interface VisitorAccount {
  readonly page: string;
  readonly name: string;
  readonly handle: string;
  readonly bio: string;
  readonly avatar: string;
  readonly verified: boolean;
  readonly liked: readonly number[];
}

interface VisitorStore {
  readonly current: AccountId;
  readonly new: VisitorAccount;
  readonly demo: VisitorAccount;
}

// 两个账号。第一次打开网站时是 new，登录以后是示例账号 demo。liked 是点过赞的图片的编号，新的在前
const ACCOUNTS: Record<AccountId, VisitorAccount> = {
  demo: {
    page: '/profile?demo',
    name: '奶蛙君',
    handle: 'naiwa_archivist',
    bio: '资深奶蛙表情包收藏家 · 记录每一只经典、魔性与艺术形态的奶蛙。',
    avatar: '/images/naiwa-42.webp',
    verified: true,
    liked: [29, 43, 3, 9, 42, 48, 16, 23, 49, 45, 46, 50, 15, 51, 22, 24, 44, 47],
  },
  // 还没有登录的访客，注册以后也是它。用户名和简介留空，页面会显示占位的文字
  new: {
    page: '/profile',
    name: '新收藏家',
    handle: '',
    bio: '',
    avatar: '/images/avatar-empty.svg',
    verified: false,
    liked: [],
  },
};

const VISITOR_KEY = 'naiwa-visitor';
const listeners = new Set<() => void>();

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === 'object' && value !== null;
}

function readNumberArray(value: unknown, fallback: readonly number[]): readonly number[] {
  if (!Array.isArray(value)) return fallback;
  return value.filter((item): item is number => typeof item === 'number');
}

function readVisitors(): VisitorStore {
  let stored: Record<string, unknown> | null = null;
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(VISITOR_KEY) ?? 'null');
    if (isRecord(parsed)) stored = parsed;
  } catch {
    // 存的内容坏了，或者浏览器不让读，就当作第一次来
  }

  // 存下的资料可能是旧的，缺的用上面的补
  const readAccount = (name: AccountId): VisitorAccount => {
    const base = ACCOUNTS[name];
    const savedRaw = stored && isRecord(stored[name]) ? stored[name] : null;
    if (!savedRaw) return base;
    return {
      page: base.page,
      name: typeof savedRaw.name === 'string' ? savedRaw.name : base.name,
      handle: typeof savedRaw.handle === 'string' ? savedRaw.handle : base.handle,
      bio: typeof savedRaw.bio === 'string' ? savedRaw.bio : base.bio,
      avatar: typeof savedRaw.avatar === 'string' ? savedRaw.avatar : base.avatar,
      verified: base.verified,
      // 以前收藏和点赞是分开的，收藏的图片存在 saved 里。现在它们也算点过赞
      liked: [...new Set([...readNumberArray(savedRaw.saved, []), ...readNumberArray(savedRaw.liked, base.liked)])],
    };
  };

  const current: AccountId = stored?.current === 'demo' ? 'demo' : 'new';
  return {
    current,
    new: readAccount('new'),
    demo: readAccount('demo'),
  };
}

let visitors: VisitorStore = readVisitors();

function emitChange(): void {
  for (const listener of listeners) listener();
}

function writeVisitors(changes: Partial<VisitorStore>): void {
  visitors = { ...visitors, ...changes };
  try {
    localStorage.setItem(VISITOR_KEY, JSON.stringify(visitors));
  } catch {
    // 存不下，或者浏览器不让存，就只在这个标签页里记着
  }
  emitChange();
}

function refreshVisitors(): void {
  visitors = readVisitors();
  emitChange();
}

// 别的标签页改了内容。或者按返回键回到这一页，而浏览器恢复的是离开时的样子
window.addEventListener('storage', refreshVisitors);
window.addEventListener('pageshow', (event) => {
  if (event.persisted) refreshVisitors();
});

export function getVisitor(): VisitorAccount {
  return visitors[visitors.current];
}

export function updateVisitor(changes: Partial<Pick<VisitorAccount, 'name' | 'handle' | 'bio' | 'avatar' | 'liked'>>): void {
  writeVisitors({ [visitors.current]: { ...getVisitor(), ...changes } });
}

// 点赞，再点一次取消。点过赞的图片都留在个人主页里，所以没有另外的收藏
export function toggleLiked(id: number): void {
  const { liked } = getVisitor();
  updateVisitor({ liked: liked.includes(id) ? liked.filter((other) => other !== id) : [id, ...liked] });
}

export function switchVisitor(account: AccountId): void {
  if (account !== visitors.current) writeVisitors({ current: account });
}

// 换上刚填的昵称，注册以前的点赞和资料都留着
export function signUpVisitor(name: string): void {
  writeVisitors({ current: 'new', new: { ...visitors.new, name } });
}

function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

/** 现在的账号。它变了以后，用到它的组件会重新显示 */
export function useVisitor(): VisitorAccount {
  return useSyncExternalStore(subscribe, getVisitor);
}
