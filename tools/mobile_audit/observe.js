// 用页面时钟和真实事件计时，避开 Playwright 的进程往返和 locator 轮询时间。
(() => {
  const times = window.mobileAudit = {};
  const gallery = '.page-explore .gallery';
  const result = gallery + ' .card[data-code="NW-000003"] img';
  const matched = () => new URLSearchParams(location.search).get('q') === '海边双笑'
    && document.querySelector('.search-status')?.textContent === '“海边双笑” 找到 1 只奶蛙'
    && document.querySelector(gallery)?.ariaBusy === 'false';

  // srcset 可能让浏览器选中与 src 不同的文件。只认当前卡片对应的同源图片。
  function correctImage(img, original) {
    if (!img.currentSrc) return false;
    const url = new URL(img.currentSrc);
    const match = /^\/api\/v1\/memes\/([1-9]\d*)\/image$/.exec(url.pathname);
    const sizes = url.searchParams.getAll('size');
    if (url.origin !== location.origin || !match || sizes.length !== 1) return false;
    if (original) return match[1] === '3' && sizes[0] === 'original';
    return ['320', '640'].includes(sizes[0])
      && img.closest('.card')?.dataset.code === 'NW-' + match[1].padStart(6, '0');
  }

  function visible(img, original) {
    if (!img.complete || !img.naturalWidth || !img.naturalHeight || !correctImage(img, original) ||
        !img.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
    // 只计算图像内容，排除边框和内边距。将 CSS 尺寸换算成动画缩放后的视口坐标。
    const css = getComputedStyle(img);
    const inset = side => parseFloat(css['border' + side + 'Width']) + parseFloat(css['padding' + side]);
    function midpoint(start, end, limit, size, before, after) {
      const total = parseFloat(size) + (css.boxSizing === 'border-box' ? 0 : before + after);
      if (total <= before + after) return null;
      const scale = (end - start) / total;
      const from = Math.max(0, start + before * scale);
      const to = Math.min(limit, end - after * scale);
      return to > from ? (from + to) / 2 : null;
    }
    const { left, right, top, bottom } = img.getBoundingClientRect();
    const x = midpoint(left, right, innerWidth, css.width, inset('Left'), inset('Right'));
    const y = midpoint(top, bottom, innerHeight, css.height, inset('Top'), inset('Bottom'));
    return x !== null && y !== null && document.elementFromPoint(x, y) === img;
  }

  function measure(name, selector, ready = () => true, start = performance.now()) {
    const original = name === 'original';
    const pending = new WeakSet();
    function frame() {
      if (name in times) return;
      if (ready()) for (const img of document.querySelectorAll(selector)) {
        if (!visible(img, original) || pending.has(img)) continue;
        pending.add(img);
        const src = img.currentSrc;
        img.decode().then(() => {
          if (ready() && img.matches(selector) && img.currentSrc === src && visible(img, original)) {
            times[name] ??= performance.now() - start;
          }
        }, () => {}).finally(() => pending.delete(img));
      }
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  measure('first', gallery + ' .card img', undefined, 0);
  addEventListener('submit', event => {
    if (!event.target.matches('form[role=search]')) return;
    const start = performance.now();
    times.preview = matched();
    measure('search', result, matched, start);
  }, true);
  addEventListener('click', event => {
    if (event.target.closest('a[href="/picture/NW-000003"]')) {
      measure('original', '.picture-stage img');
    } else if (event.target.closest('button[aria-label="返回"]')) {
      measure('returned', result, matched);
    } else if (event.target.closest('button[aria-label="清空搜索"]')) {
      measure('recovered', gallery + ' .card[data-code="NW-000051"] img');
    }
  }, true);
})();
