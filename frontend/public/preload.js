// 异步脚本执行时字体样式表可能已经加载完成。
const fonts = document.getElementById('web-fonts');
if (fonts) fonts.media = 'all';

// 加载首页脚本时就开始解码第一圈照片。滚动不用等待解码结束。
if (location.pathname === '/' || location.pathname === '/index.html') {
  for (let i = 1; i <= 10; i++) {
    const photo = new Image();
    photo.src = '/images/ring-classic-' + i + '.webp';
    photo.decode?.().catch(() => {});
  }
}
