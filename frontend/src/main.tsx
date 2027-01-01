// 与 preload.js 共用一次能力判断。轻量版不下载 React 和完整版样式。
if (document.documentElement.classList.contains('lite')) {
  void import('./lite');
} else {
  void import('./full');
}
