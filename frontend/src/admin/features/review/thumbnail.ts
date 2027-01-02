// 收件箱返回的是原图。只加载停留在可视区的图片，给当前审核的大图留出带宽。
const MAX_LOADING = 4;
const KEEP_RECENT = 12;
const pending = new Map<HTMLImageElement, number>();
const waiting = new Set<HTMLImageElement>();
const loading = new Map<HTMLImageElement, Promise<void>>();
const recent = new Set<HTMLImageElement>();
let observer: IntersectionObserver | undefined;

function loadNext() {
  for (const image of waiting) {
    if (loading.size >= MAX_LOADING) break;
    waiting.delete(image);
    image.src = image.dataset.src!;
    const job = image.decode();
    loading.set(image, job);
    function finish(state: 'ready' | 'failed') {
      // 移出视口会取消解码。快速滚回时，旧任务不能覆盖新任务。
      if (loading.get(image) !== job) return;
      loading.delete(image);
      image.dataset.state = state;
      loadNext();
    }
    job.then(() => finish('ready'), () => finish('failed'));
  }
}

function release(image: HTMLImageElement) {
  const timer = pending.get(image);
  if (timer !== undefined) window.clearTimeout(timer);
  pending.delete(image);
  waiting.delete(image);
  if (!image.hasAttribute('src')) return;
  recent.delete(image);
  if (loading.delete(image)) queueMicrotask(loadNext);
  image.removeAttribute('src');
  delete image.dataset.state;
}

function update(changes: IntersectionObserverEntry[]) {
  for (const { target, isIntersecting } of changes) {
    const image = target as HTMLImageElement;
    if (!image.isConnected) continue;
    if (isIntersecting) {
      recent.delete(image);
      if (image.hasAttribute('src')) continue;
      pending.set(image, window.setTimeout(() => {
        pending.delete(image);
        waiting.add(image);
        loadNext();
      }, 60));
    } else if (image.dataset.state === 'ready') {
      recent.add(image);
      if (recent.size > KEEP_RECENT) release(recent.values().next().value!);
    } else {
      release(image);
    }
  }
}

/** 同时受窗口、队列和弹窗裁剪。新增或移除图片时只更新对应的观察项。 */
export function observeThumbnail(image: HTMLImageElement) {
  const shared = observer ??= new IntersectionObserver(update);
  shared.observe(image);
  return () => {
    shared.unobserve(image);
    release(image);
  };
}
