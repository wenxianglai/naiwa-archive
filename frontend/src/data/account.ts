// 现在登录的账号。登录以后，浏览器带着一个页面读不到的 Cookie，所以打开网站时要问一次接口：现在是谁
import { useEffect, useState } from 'react';
import { ApiError, type AvatarList, type LoginAccount, type Profile, type Registration, type UpdateProfile } from '../../naiwa';
import { api, isError } from './api';
import { createStore, storageKey } from './store';

/** null 是没有登录的访客，undefined 是还没有问到 */
export type Account = Profile | null | undefined;

// 上次的账号存在浏览器里，打开网站时先显示它，不用等接口。它只用来显示，能做什么由 Cookie 决定。
// 退出后只保留登录账号，密码和恢复码不写入浏览器存储。
const ACCOUNT_KEY = storageKey('naiwa-account');
interface Remembered {
  readonly profile?: Profile | null;
  readonly lastId?: number;
  readonly lastLogin?: LoginAccount | null;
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
let accountVersion = 0;
let latestCheck = 0;
export const getAccount = account.get;
export const useAccount = account.use;

export function lastLogin(): LoginAccount | null {
  const saved = readRemembered();
  return saved.lastLogin ?? saved.lastId ?? null;
}

const switchListeners = new Set<() => void>();
/** 换了账号、退出或者登录过期时调用。前一个人点过哪些赞，这时都要丢掉 */
export function onAccountSwitch(listener: () => void): void {
  switchListeners.add(listener);
}

function setAccount(next: Profile | null, login: LoginAccount | null = next?.login_name ?? next?.id ?? lastLogin()): void {
  accountVersion += 1;
  const before = account.get();
  const isSwitch = before !== undefined && before?.id !== next?.id;
  remember({ profile: next, lastLogin: login });
  if (isSwitch) {
    api.discardPendingMemberWrites();
    for (const listener of switchListeners) listener();
  }
  account.set(next);
}

/** 问接口现在是谁。没有连上时，先当作还是原来的人 */
export async function checkAccount(): Promise<void> {
  const version = accountVersion;
  const check = ++latestCheck;
  const isCurrent = () => version === accountVersion && check === latestCheck;
  try {
    const { data } = await api.me();
    if (isCurrent()) setAccount(data);
  } catch (error) {
    if (isCurrent() && isError(error, 'AUTH_REQUIRED')) setAccount(null);
    // 首次读取失败且没有缓存时结束等待，保留本地记住的登录信息。
    else if (isCurrent() && account.get() === undefined) account.set(null);
  }
}

// 在别的标签页登录或退出了。或者按返回键回到这一页，而浏览器恢复的是离开时的样子
window.addEventListener('storage', (event) => {
  if (event.key === ACCOUNT_KEY) void checkAccount();
});
window.addEventListener('pageshow', (event) => {
  if (event.persisted) void checkAccount();
});

/** 超时时，服务器可能已经改了登录状态。只核对账号，不重发写入。 */
async function sessionRequest<Result>(request: Promise<Result>, requiresLogin = false): Promise<Result> {
  const version = accountVersion;
  const owner = account.get();
  try {
    const result = await request;
    // 另一个标签页换了账号时，旧账号的资料和恢复码都不能用在新账号上。
    if (requiresLogin && owner !== undefined && owner?.id !== account.get()?.id) {
      throw new ApiError(0, 'ACCOUNT_CHANGED', '登录账号已更换');
    }
    return result;
  } catch (error) {
    if (requiresLogin && version === accountVersion && isError(error, 'AUTH_REQUIRED')) setAccount(null);
    if (isError(error, 'TIMEOUT')) void checkAccount();
    throw error;
  }
}

/** 要登录才能做的事。登录过期了，页面也回到访客的样子 */
export function asMember<Result>(request: Promise<Result>): Promise<Result> {
  return sessionRequest(request, true);
}

export async function logIn(account: LoginAccount, password: string): Promise<void> {
  setAccount((await sessionRequest(api.login(account, password))).data);
}

export async function signUp(fields: Registration) {
  const { data, recovery_code: recoveryCode } = await sessionRequest(api.register(fields));
  setAccount(data);
  return { userId: data.id, loginName: data.login_name, code: recoveryCode };
}

export async function logOut(): Promise<void> {
  await sessionRequest(api.logout());
  setAccount(null);
}

export async function logOutAll(): Promise<void> {
  await asMember(api.logoutAll());
  setAccount(null);
}

export async function saveProfile(fields: UpdateProfile): Promise<void> {
  setAccount((await asMember(api.updateProfile(fields))).data);
}

export function useAvatarChoices(open: boolean) {
  const [choices, setChoices] = useState<AvatarList | null>();
  const [version, setVersion] = useState(0);
  useEffect(() => {
    setChoices(undefined);
    if (!open) return;
    let current = true;
    api.avatars().then(
      (list) => { if (current) setChoices(list); },
      () => { if (current) setChoices(null); },
    );
    return () => { current = false; };
  }, [open, version]);

  return {
    avatars: choices === null ? null : choices?.data,
    allowCustomAvatar: choices?.allow_custom_avatar === true,
    reload: () => setVersion((now) => now + 1),
  };
}

export async function uploadAvatar(file: Blob | Uint8Array): Promise<void> {
  setAccount((await asMember(api.uploadAvatar(file))).data);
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
export async function resetPassword(identity: LoginAccount, recoveryCode: string, password: string) {
  const { data, recovery_code: code } = await sessionRequest(api.resetPassword(identity, recoveryCode, password));
  const current = account.get();
  if (!current || current.id === data.id) setAccount(null, data.login_name ?? data.id);
  return { userId: data.id, loginName: data.login_name, code };
}

/** 注销以后，这个 ID 不能再登录 */
export async function deleteAccount(password: string): Promise<void> {
  await asMember(api.deleteAccount(password));
  setAccount(null, null);
}

/** 没有选头像时，用一个空的 */
export function avatarOf(profile?: Pick<Profile, 'avatar_id' | 'custom_avatar'> | null): string {
  if (profile?.custom_avatar) return api.myAvatarImage(profile.custom_avatar);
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
