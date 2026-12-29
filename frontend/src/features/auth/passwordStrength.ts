import { checkNewPassword } from './authValidation.ts';

export interface StrengthResult {
  /** 亮起几格 */
  readonly level: 1 | 2 | 3;
  readonly tip: string;
}

export function passwordStrength(password: string): StrengthResult | null {
  if (!password) return null;
  const problem = checkNewPassword(password);
  if (problem) return { level: 1, tip: problem };

  const kinds = [/[a-z]/, /[A-Z]/, /\d/, /[^A-Za-z0-9]/].filter((kind) => kind.test(password));
  if (kinds.length <= 1) return { level: 1, tip: '弱 · 建议混合大小写字母、数字和符号' };
  if (kinds.length === 2) return { level: 2, tip: '中 · 再加点长度或符号会更安全' };
  return { level: 3, tip: '强 · 密码比较安全' };
}
