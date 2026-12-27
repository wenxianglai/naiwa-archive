import { checkNewPassword } from './authValidation';

export interface StrengthResult {
  /** 亮起几格 */
  readonly level: 1 | 2 | 3;
  readonly tip: string;
}

export function passwordStrength(password: string): StrengthResult | null {
  if (!password) return null;
  const problem = checkNewPassword(password);
  if (problem) return { level: 1, tip: problem };

  // 小写字母、大写字母、数字、符号，每用到一类得一分。满 12 位再加一分
  const kinds = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((kind) => kind.test(password));
  const score = kinds.length + (password.length >= 12 ? 1 : 0);
  if (score <= 2) return { level: 1, tip: '弱 · 建议混合大小写字母、数字和符号' };
  if (score === 3) return { level: 2, tip: '中 · 再加点长度或符号会更安全' };
  return { level: 3, tip: '强 · 密码比较安全' };
}
