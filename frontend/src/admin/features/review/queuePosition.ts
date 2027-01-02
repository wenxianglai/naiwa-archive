/** 记住拖动开始时最上方的图片和被裁掉的比例。跨列数来回拖动时，始终对齐同一张。 */
export function rememberQueuePosition(queue: HTMLElement): () => void {
  const { scrollTop, offsetTop, children } = queue;
  if (!scrollTop) return () => { queue.scrollTop = 0; };
  if (scrollTop + queue.clientHeight >= queue.scrollHeight - 1) {
    return () => { queue.scrollTop = queue.scrollHeight; };
  }

  // 格子按行排列，二分查找首个底边在可视区域内的格子。
  let start = 0;
  let end = children.length;
  while (start < end) {
    const mid = Math.floor((start + end) / 2);
    const tile = children[mid] as HTMLElement;
    if (tile.offsetTop + tile.offsetHeight <= offsetTop + scrollTop) start = mid + 1;
    else end = mid;
  }
  const anchor = children[start] as HTMLElement | undefined;
  if (!anchor?.offsetHeight) return () => {};
  const crop = (scrollTop + offsetTop - anchor.offsetTop) / anchor.offsetHeight;
  return () => {
    if (anchor.parentElement === queue) {
      queue.scrollTop = anchor.offsetTop - queue.offsetTop + crop * anchor.offsetHeight;
    }
  };
}
