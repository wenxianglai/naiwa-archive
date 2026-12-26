// 图片的宽和高。接口里没有，要等图片载入以后才知道，所以知道以后就记在浏览器里。
// 再看到同一张图片时，一开始就能给它留好位置，页面不会跳动
import { createStore } from './store';

export interface PictureSize {
  readonly width: number;
  readonly height: number;
}

const SIZES_KEY = 'naiwa-sizes';

function readSizes(): Map<number, PictureSize> {
  try {
    const saved = JSON.parse(localStorage.getItem(SIZES_KEY) ?? '[]') as [number, number, number][];
    return new Map(saved.map(([id, width, height]) => [id, { width, height }]));
  } catch {
    return new Map();
  }
}

const sizes = createStore<ReadonlyMap<number, PictureSize>>(readSizes());
export const useSizes = sizes.use;

window.addEventListener('pagehide', () => {
  try {
    const saved = [...sizes.get()].map(([id, { width, height }]) => [id, width, height]);
    localStorage.setItem(SIZES_KEY, JSON.stringify(saved));
  } catch {
    // 存不下，或者浏览器不让存，下次就再量一次
  }
});

// 一屏图片几乎同时载入，等到下一帧再一起更新，页面只用重新排一次
let waiting: Map<number, PictureSize> | null = null;

/** 图片载入以后调用。同一张图片有几种大小，记最大的，因为小图不放大时要用到 */
export function rememberSize(id: number, image: HTMLImageElement): void {
  const { naturalWidth: width, naturalHeight: height } = image;
  if (width === 0 || height === 0) return;
  const known = waiting?.get(id) ?? sizes.get().get(id);
  if (known) {
    const isSameShape = Math.abs(known.width / known.height - width / height) < 0.01;
    if (isSameShape && known.width >= width) return;
  }
  if (!waiting) {
    waiting = new Map(sizes.get());
    requestAnimationFrame(() => {
      if (waiting) sizes.set(waiting);
      waiting = null;
    });
  }
  waiting.set(id, { width, height });
}
