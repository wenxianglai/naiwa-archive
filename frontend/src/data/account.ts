// 现在登录的账号。登录以后，浏览器带着一个页面读不到的 Cookie，所以打开网站时要问一次接口：现在是谁
import type { Profile, Registration, UpdateProfile } from '../../naiwa';
import { api, isError } from './api';
import { createStore } from './store';

/** null 是没有登录的访客，undefined 是还没有问到 */
export type Account = Profile | null | undefined;

// 上次的账号存在浏览器里，打开网站时先显示它，不用等接口。它只用来显示，能做什么由 Cookie 决定。
// 退出以后只留下 ID，登录时不用再想自己是几号。密码和恢复码不能存在这里
const ACCOUNT_KEY = 'naiwa-account';
interface Remembered {
  readonly profile?: Profile | null;
  readonly lastId?: number | null;
}

function readRemembered(): Remembered {
  try {
    return (JSON.parse(localStorage.getItem(ACCOUNT_KEY) ?? 'null') as Remembered | null) ?? {};
  } catch {
    return {};
  }
}

function remember(remembered: Remembered): void {
  try {
    localStorage.setItem(ACCOUNT_KEY, JSON.stringify(remembered));
  } catch {
    // 浏览器不让存，下次打开时问到了再显示
  }
}

const account = createStore<Account>(readRemembered().profile);
export const getAccount = account.get;
export const useAccount = account.use;

/** 这台设备上次登录的 ID */
export const lastUserId = (): number | null => readRemembered().lastId ?? null;

const switchListeners = new Set<() => void>();
/** 换了账号、退出或者登录过期时调用。前一个人点过哪些赞，这时都要丢掉 */
export function onAccountSwitch(listener: () => void): void {
  switchListeners.add(listener);
}

function setAccount(next: Profile | null, lastId = next?.id ?? lastUserId()): void {
  const before = account.get();
  const isSwitch = before !== undefined && before?.id !== next?.id;
  remember({ profile: next, lastId });
  if (isSwitch) for (const listener of switchListeners) listener();
  account.set(next);
}

/** 问接口现在是谁。没有连上时，先当作还是原来的人 */
export async function checkAccount(): Promise<void> {
  try {
    setAccount((await api.me()).data);
  } catch (error) {
    if (isError(error, 'AUTH_REQUIRED')) setAccount(null);
  }
}

// 在别的标签页登录或退出了。或者按返回键回到这一页，而浏览器恢复的是离开时的样子
window.addEventListener('storage', (event) => {
  if (event.key === ACCOUNT_KEY) void checkAccount();
});
window.addEventListener('pageshow', (event) => {
  if (event.persisted) void checkAccount();
});

/** 要登录才能做的事。登录过期了，页面也回到访客的样子 */
export async function asMember<Result>(request: Promise<Result>): Promise<Result> {
  try {
    return await request;
  } catch (error) {
    if (isError(error, 'AUTH_REQUIRED')) setAccount(null);
    throw error;
  }
}

export async function logIn(id: number, password: string): Promise<void> {
  setAccount((await api.login(id, password)).data);
}

/** 注册以后就是登录的。返回恢复码，接口只给这一次 */
export async function signUp(fields: Registration): Promise<string> {
  const { data, recovery_code: recoveryCode } = await api.register(fields);
  setAccount(data);
  return recoveryCode;
}

export async function logOut(): Promise<void> {
  await api.logout();
  setAccount(null);
}

export async function saveProfile(fields: UpdateProfile): Promise<void> {
  setAccount((await asMember(api.updateProfile(fields))).data);
}

/** 改好以后，所有设备都要用新密码重新登录，这一台也是 */
export async function changePassword(current: string, next: string): Promise<void> {
  await asMember(api.changePassword(current, next));
  setAccount(null);
}

/** 返回新的恢复码。旧的马上失效 */
export async function renewRecoveryCode(password: string): Promise<string> {
  return (await asMember(api.renewRecoveryCode(password))).recovery_code;
}

/** 用恢复码换密码，返回新的恢复码。所有设备都要重新登录 */
export async function resetPassword(id: number, recoveryCode: string, password: string): Promise<string> {
  const { recovery_code: nextCode } = await api.resetPassword(id, recoveryCode, password);
  setAccount(null, id);
  return nextCode;
}

/** 注销以后，这个 ID 不能再登录 */
export async function deleteAccount(password: string): Promise<void> {
  await asMember(api.deleteAccount(password));
  setAccount(null, null);
}

/** 没有选头像时，用一个空的 */
export function avatarOf(profile?: Pick<Profile, 'avatar_id'> | null): string {
  return profile?.avatar_id ? api.avatarImage(profile.avatar_id) : '/images/avatar-empty.svg';
}

// ---------- 请访客登录 ----------

/** 访客点了哪张图片的赞，或者想参与评论 */
export type LoginPromptReason = number | 'comment';

const promptedFor = createStore<LoginPromptReason | null>(null);
/** 正在请访客登录，为了什么。null 表示没有 */
export const useLoginPrompt = promptedFor.use;
export const askToLogIn = (reason: LoginPromptReason): void => promptedFor.set(reason);
export const closeLoginPrompt = (): void => promptedFor.set(null);
