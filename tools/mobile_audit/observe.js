// 用页面时钟和真实事件计时，避开 Playwright 的进程往返和 locator 轮询时间。
(() => {
  const times = window.mobileAudit = {};
  const gallery = '.page-explore .gallery';
  const result = gallery + ' [data-code="NW-000003"] img[src*="/3/image?size="]';
  const matched = () => new URLSearchParams(location.search).get('q') === '海边双笑'
    && document.querySelector('.search-status')?.textContent === '“海边双笑” 找到 1 只奶蛙'
    && document.querySelector(gallery)?.ariaBusy === 'false';
  function visible(img) {
    if (!img.complete || !img.naturalWidth || !img.naturalHeight ||
        !img.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true })) return false;
    const { left, right, top, bottom } = img.getBoundingClientRect();
    if (top >= innerHeight || bottom <= 0 || left >= innerWidth || right <= 0) return false;
    const hit = document.elementFromPoint((Math.max(left, 0) + Math.min(right, innerWidth)) / 2,
      (Math.max(top, 0) + Math.min(bottom, innerHeight)) / 2);
    return hit?.closest('.card,.picture-stage') === img.closest('.card,.picture-stage');
  }

  function measure(name, selector, ready = () => true, start = performance.now()) {
    const pending = new WeakSet();
    function frame() {
      if (name in times) return;
      if (ready()) for (const img of document.querySelectorAll(selector)) {
        if (!visible(img) || pending.has(img)) continue;
        pending.add(img);
        const src = img.currentSrc;
        img.decode().then(() => {
          if (ready() && img.matches(selector) && img.currentSrc === src && visible(img)) {
            times[name] ??= performance.now() - start;
          }
        }, () => {}).finally(() => pending.delete(img));
      }
      requestAnimationFrame(frame);
    }
    requestAnimationFrame(frame);
  }

  measure('first', gallery + ' .card img[src]', undefined, 0);
  addEventListener('submit', event => {
    if (!event.target.matches('form[role=search]')) return;
    const start = performance.now();
    times.preview = matched();
    measure('search', result, matched, start);
  }, true);
  addEventListener('click', event => {
    if (event.target.closest('a[href="/picture/NW-000003"]')) {
      measure('original', '.picture-stage img[src$="/3/image?size=original"]');
    } else if (event.target.closest('button[aria-label="返回"]')) {
      measure('returned', result, matched);
    } else if (event.target.closest('button[aria-label="清空搜索"]')) {
      measure('recovered', gallery + ' [data-code="NW-000051"] img[src*="/51/image?size="]');
    }
  }, true);
})();
