// 连点两下时，第二下可能不算：如果第一下换掉了手指下面的东西，半秒以内的第二下就不算。
// 对所有页面的按钮和链接都有效，见 README.md 的“改页面时要知道的”
export function ignoreSecondPress(): void {
  let lastClick: { time: number; x: number; y: number; control: Element | null } = {
    time: -Infinity,
    x: 0,
    y: 0,
    control: null,
  };
  const controlOf = (element: EventTarget | null): Element | null =>
    element instanceof Element ? (element.closest('a, button') ?? element) : null;

  // 两次点击之间已填写当前密码，确认按钮即使在原位置也应立即响应。
  document.addEventListener(
    'input',
    (event) => {
      if (event.isTrusted && event.target instanceof HTMLInputElement && event.target.autocomplete === 'current-password') {
        lastClick.time = -Infinity;
      }
    },
    true,
  );

  // Firefox 用键盘打开链接时，点击事件的 detail 也可能是 1。按键时先清掉上次点击的时间。
  document.addEventListener(
    'keydown',
    (event) => {
      if (event.key === 'Enter' || event.key === ' ') lastClick.time = -Infinity;
    },
    true,
  );

  document.addEventListener(
    'click',
    (event) => {
      const { time, x, y, control } = lastClick;
      const isSecond =
        event.detail > 0 && event.timeStamp - time < 500 && Math.hypot(event.clientX - x, event.clientY - y) < 40;
      // 上次点的地方，现在是什么
      const controlNow = controlOf(document.elementFromPoint(x, y));
      // 点了一张图片，马上又点旁边那张，也不算连点。但第一张卡片已经不在页面上时不算这条例外，
      // 不然点开一张图片以后，手指下面恰好换成相似图片的卡片，连点两下会打开两张图片
      const isNeighbour =
        !!control?.isConnected &&
        control.matches('.card') &&
        event.target instanceof Element &&
        !!event.target.closest('.card');

      if (isSecond && !isNeighbour && controlNow !== control) {
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      lastClick = { time: event.timeStamp, x: event.clientX, y: event.clientY, control: controlOf(event.target) };
    },
    true, // 先于按钮自己的点击执行
  );
}
