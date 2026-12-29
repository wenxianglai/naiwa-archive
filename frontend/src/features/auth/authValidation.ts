// 填表单时的检查，规则和接口的一样，见 docs/ACCOUNTS.md。返回要显示的提示，没有问题就返回空字符串

/** 用户 ID 是昵称后面的数字，所以“12”和“小蛙#12”都是 12。看不出是几号时返回 null */
export function parseUserId(text: string): number | null {
  const digits = /^(?:.*#)?\s*(\d{1,15})$/.exec(text.normalize('NFKC').trim())?.[1];
  return Number(digits) || null;
}

// 与后端 NAME_PATTERN 的汉字范围一致，避免旧浏览器的 Unicode 版本影响登录。
const NAME = /^[〇A-Za-z0-9_\u3400-\u4dbf\u4e00-\u9fff\ufa0e\ufa0f\ufa11\ufa13\ufa14\ufa1f\ufa21\ufa23\ufa24\ufa27-\ufa29\u{20000}-\u{2a6df}\u{2a700}-\u{2b81d}\u{2b820}-\u{2cead}\u{2ceb0}-\u{2ebe0}\u{2ebf0}-\u{2ee5d}\u{30000}-\u{3134a}\u{31350}-\u{33479}]+$/u;

export function checkLoginName(text: string): string {
  const name = text.trim();
  if (!name) return '请填写登录用户名';
  if (!NAME.test(name)) return '只能用汉字、英文字母、数字和下划线';
  if (/^[0-9_]+$/.test(name)) return '登录用户名里至少要有一个汉字或英文字母';
  const length = [...name].length;
  return length < 2 || length > 20 ? '登录用户名要有 2 到 20 个字' : '';
}

export function parseLogin(text: string): string | number | null {
  const id = parseUserId(text);
  if (id !== null) return id;
  return checkLoginName(text) ? null : text.trim();
}

export function checkNickname(text: string): string {
  const nickname = text.trim();
  if (!nickname) return '先取个昵称吧';
  if (!NAME.test(nickname)) return '只能用汉字、英文字母、数字和下划线';
  const length = [...nickname].length;
  return length < 2 || length > 20 ? '昵称要有 2 到 20 个字' : '';
}

const MIN_PASSWORD_LENGTH = 6;
const MAX_PASSWORD_LENGTH = 128;

export function checkNewPassword(password: string): string {
  if (!password) return '请填写密码';
  const length = [...password].length;
  if (length < MIN_PASSWORD_LENGTH) return `再输入 ${MIN_PASSWORD_LENGTH - length} 个字符`;
  if (length > MAX_PASSWORD_LENGTH) return `请删掉 ${length - MAX_PASSWORD_LENGTH} 个字符`;
  return '';
}

export function newPasswordHint(password: string): string {
  if (!password) return `密码要有 ${MIN_PASSWORD_LENGTH} 到 ${MAX_PASSWORD_LENGTH} 个字符`;
  return checkNewPassword(password) || '密码长度符合要求';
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
