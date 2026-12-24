/** 返回要显示的提示。没有问题就返回空字符串 */
export function checkAccount(text: string): string {
  const account = text.normalize('NFKC').trim();
  if (!account) return '请填写手机号或邮箱';
  // 手机自动填写的号码常常带着 +86 和空格
  const isPhone = /^(\+?86|0086)?1\d{10}$/.test(account.replace(/[\s()-]/g, ''));
  const isEmail = /^\S+@\S+\.\S+$/.test(account);
  return isPhone || isEmail ? '' : '手机号或邮箱格式不对';
}

/** 换画面以后调用 */
export function enterScreen(): void {
  // 焦点放在新标题上：读屏软件会念出来，按 Tab 接着到第一个输入框或按钮
  document.querySelector<HTMLElement>('h1')?.focus();

  // 连点两下按钮时，第二下会落在新画面的按钮上，所以半秒内的第二下不算。
  // detail 是连续点的第几下。手机和平板上可能一直是 1，所以那里每一下都不算。用键盘时是 0，照常处理
  const isTouchScreen = window.matchMedia('(pointer: coarse)').matches;
  const ignoreSecondClick = (event: MouseEvent) => {
    if (event.detail > 1 || (event.detail === 1 && isTouchScreen)) {
      event.preventDefault();
      event.stopPropagation();
    }
  };
  document.addEventListener('click', ignoreSecondClick, true);
  window.setTimeout(() => document.removeEventListener('click', ignoreSecondClick, true), 500);
}
