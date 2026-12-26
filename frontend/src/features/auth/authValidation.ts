// 填表单时的检查，规则和接口的一样，见 docs/ACCOUNTS.md。返回要显示的提示，没有问题就返回空字符串

/** 用户 ID 是昵称后面的数字，所以“12”和“小蛙#12”都是 12。看不出是几号时返回 null */
export function parseUserId(text: string): number | null {
  const digits = /^(?:.*#)?\s*(\d{1,15})$/.exec(text.normalize('NFKC').trim())?.[1];
  return Number(digits) || null;
}

export function checkUserId(text: string): string {
  if (!text.trim()) return '请填写用户 ID';
  return parseUserId(text) ? '' : 'ID 是一个数字，例如 小蛙#12 里的 12';
}

export function checkNickname(text: string): string {
  const nickname = text.trim();
  if (!nickname) return '先取个昵称吧';
  if (!/^[\p{Unified_Ideograph}〇A-Za-z0-9_]+$/u.test(nickname)) return '只能用汉字、英文字母、数字和下划线';
  const length = [...nickname].length;
  return length < 2 || length > 20 ? '昵称要有 2 到 20 个字' : '';
}

// 登录时不检查长度，因为以前的密码可能更长。空格也算，所以不要去掉
export function checkNewPassword(password: string): string {
  if (!password) return '请填写密码';
  const { length } = [...password]; // 一个表情也只算一位
  if (length < 6) return '密码至少 6 位';
  return length > 15 ? '密码最多 15 位' : '';
}

/** 换画面以后调用 */
export function enterScreen(): void {
  // 焦点放在新标题上：读屏软件会念出来，按 Tab 接着到第一个输入框或按钮
  document.querySelector<HTMLElement>('h1')?.focus();

  // 连点两下按钮时，第二下会落在新画面的按钮上，所以半秒内的第二下不算。
  // 触屏连点时 detail 可能一直是 1，Firefox 用回车打开链接时也可能是 1。
  const guard = new AbortController();
  const options = { capture: true, signal: guard.signal };
  document.addEventListener('keydown', (event) => {
    if (event.key === 'Enter' || event.key === ' ') guard.abort();
  }, options);
  const isTouchScreen = window.matchMedia('(pointer: coarse)').matches;
  const ignoreSecondClick = (event: MouseEvent) => {
    if (event.detail > 1 || (event.detail === 1 && isTouchScreen)) {
      event.preventDefault();
      event.stopPropagation();
    }
  };
  document.addEventListener('click', ignoreSecondClick, options);
  window.setTimeout(() => guard.abort(), 500);
}
