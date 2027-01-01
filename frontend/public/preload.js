// 在浏览器还原滚动位置之前留出高度。首次访问不占位，以免触发滚动吸附。
(() => {
  const visit = performance.getEntriesByType('navigation')[0];
  if (!visit || visit.type !== 'navigate') document.documentElement.classList.add('restore-scroll');

  // 旧浏览器和窄屏都不提前下载桌面字体和首圈图片。
  if (!window.ResizeObserver || !window.IntersectionObserver || !window.visualViewport ||
      !Element.prototype.getAnimations || !window.matchMedia('all').addEventListener) {
    document.documentElement.classList.add('lite');
    return;
  }
  if (!window.matchMedia('(min-width: 768px)').matches) return;

  const fonts = document.createElement('link');
  fonts.rel = 'stylesheet';
  fonts.href = 'https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Noto+Sans+SC:wght@400;500;600;700;900&family=Anton&display=swap';
  document.head.appendChild(fonts);

  if (location.pathname !== '/' && location.pathname !== '/index.html') return;
  for (let i = 1; i <= 10; i++) {
    const photo = new Image();
    photo.src = '/images/ring-classic-' + i + '.webp';
    if (photo.decode) photo.decode().catch(() => {});
  }
})();
