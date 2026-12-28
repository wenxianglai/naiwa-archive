import { checkLoginName } from './authValidation.ts';

export interface RecoveryDetails {
  readonly userId: number;
  readonly loginName?: string | null;
  readonly code: string;
}

export function recoveryText({ userId, loginName, code }: RecoveryDetails): string {
  return [
    '奶蛙档案馆',
    `数字账号：${userId}`,
    `恢复码：${code}`,
    ...(loginName ? [`用户名：${loginName}`] : []),
    '忘记密码时，在“找回密码”页粘贴这段文字。',
    '请妥善保管，不要把恢复码发给别人。',
  ].join('\n');
}

export function readRecoveryText(text: string): RecoveryDetails | null {
  const [title, account, recovery, name] = text.trim().split(/\r?\n/);
  if (title !== '奶蛙档案馆') return null;
  const userId = Number(/^(?:数字账号|用户 ID)：(\d{1,15})$/.exec(account)?.[1]);
  const code = /^恢复码：(NAIWA-[\w-]+)$/.exec(recovery)?.[1];
  const loginName = name?.startsWith('用户名：') ? name.slice(4) : undefined;
  if (!userId || !code) return null;
  return loginName && !checkLoginName(loginName) ? { userId, code, loginName } : { userId, code };
}
