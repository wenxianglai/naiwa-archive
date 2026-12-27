// 登录、注册和“编辑资料”共用的表单：填了什么，每个输入框的提示，和提交
import { useState } from 'react';

/** 输入框的名字也是它的 id。登录和注册页的奶蛙看到 password 就会闭上眼睛 */
export type FieldName = 'nickname' | 'user-id' | 'recovery-code' | 'password' | 'new-password';

/** 每个输入框下面的提示。other 是和输入框无关的，例如没有连上 */
export type Problems = Partial<Record<FieldName | 'other', string>>;

/** onProblem 在填错或者没有成功时调用 */
export function useAuthForm(initial: Partial<Record<FieldName, string>>, onProblem?: () => void) {
  const [values, setValues] = useState(initial);
  const [problems, setProblems] = useState<Problems>({});
  const [isSending, setIsSending] = useState(false);
  const [isPasswordShown, setIsPasswordShown] = useState(false);

  const valueOf = (name: FieldName): string => values[name] ?? '';

  /** 一个输入框要用到的 */
  const field = (name: FieldName) => ({
    id: name,
    value: valueOf(name),
    problem: problems[name],
    onText(text: string) {
      setValues((now) => ({ ...now, [name]: text }));
      setProblems((now) => ({ ...now, [name]: undefined }));
    },
  });
  const passwordField = (name: 'password' | 'new-password' = 'password') => ({
    ...field(name),
    isShown: isPasswordShown,
    onShow: setIsPasswordShown,
  });

  function showProblems(found: Problems) {
    setProblems(found);
    onProblem?.();
    const firstWrong = [...document.querySelectorAll<HTMLInputElement>('.field')].find(
      (input) => found[input.id as FieldName],
    );
    firstWrong?.focus();
  }

  /** 没有填错时才发送。没有成功时，explain 说明哪里不对 */
  async function submit(found: Problems, send: () => Promise<void>, explain: (error: unknown) => Problems) {
    if (isSending) return;
    if (Object.values(found).some(Boolean)) {
      showProblems(found);
      return;
    }
    setProblems({});
    setIsSending(true);
    try {
      await send();
    } catch (error) {
      showProblems(explain(error));
    }
    setIsSending(false);
  }

  /** 换画面时，密码和恢复码不带到下一个画面。昵称和用户 ID 留着 */
  function forgetSecrets() {
    setValues((now) => ({ ...now, password: '', 'new-password': '', 'recovery-code': '' }));
    setProblems({});
    setIsPasswordShown(false);
  }

  return { valueOf, field, passwordField, otherProblem: problems.other, isSending, isPasswordShown, submit, forgetSecrets };
}
