export function ease(progress: number, start: number, end: number): number {
  const t = Math.max(0, Math.min(1, (progress - start) / (end - start)));
  return t * t * (3 - 2 * t);
}

// 交错发牌延迟：中心先动、两侧依次跟上，奇偶两组错开形成洗牌节奏。
// 最晚延迟不超过 0.071，配合 0.345 时长可确保在 0.43 交接前全部落位。
export function shuffleDealDelay(index: number, offset: number, originDelay: number): number {
  return Math.min(.035, originDelay * .55) + .012 * Math.abs(offset) + (index % 2 ? .012 : 0);
}

export interface ShuffleMainParams {
  progress: number;
  dealDelay: number;
  index: number;
  offset: number;
  startX: number;
  startY: number;
  startSize: number;
  startTilt: number;
  endX: number;
  endY: number;
  endSize: number;
  facing: number;
  boxWidth: number;
  boxHeight: number;
  stacked: boolean;
  parentScale: number;
}

export interface ShuffleMainPose {
  x: number;
  y: number;
  roll: number;
  yaw: number;
  size: number;
  align: number;
}

export function shuffleMainPose({
  progress,
  dealDelay,
  index,
  offset,
  startX,
  startY,
  startSize,
  startTilt,
  endX,
  endY,
  endSize,
  facing,
  boxWidth,
  boxHeight,
  stacked,
  parentScale,
}: ShuffleMainParams): ShuffleMainPose {
  const packet = index % 2 === 0 ? -1 : 1;
  const t = progress - dealDelay;
  const u = ease(t, 0, .345);
  const fanT = ease(t, .06, .345);
  const settleT = ease(t, .18, .345);
  const inv = 1 - u;
  const arch = 4 * u * inv;

  const deckX = endX * .44 + (packet * boxWidth * .028) / parentScale;
  const deckY = endY + ((stacked ? -1 : 1) * boxHeight * (.055 + .014 * Math.abs(offset)) + packet * boxHeight * .036) / parentScale;

  const x = inv * inv * startX + 2 * inv * u * deckX + u * u * endX;
  const y = inv * inv * startY + 2 * inv * u * deckY + u * u * endY;

  const deckTilt = -offset * 5.2 + packet * 7.5;
  const deckYaw = -packet * (16 + 5 * Math.abs(offset));
  const roll = startTilt * (1 - u) + deckTilt * arch * (1 - settleT * .5);
  const yaw = (facing * fanT + deckYaw * arch * (1 - settleT * .4)) || 0;
  const size = (startSize + (endSize - startSize) * u) * (1 + .045 * packet * arch * (1 - settleT));

  return { x, y, roll, yaw, size, align: u };
}

export interface ShuffleFollowerParams {
  progress: number;
  offset: number;
  slot: number;
  count: number;
  itemDelay: number;
  startX: number;
  startY: number;
  startScale: number;
  startTilt: number;
  itemWidth: number;
  parentX: number;
  parentY: number;
  parentSize: number;
  baseAlpha: number;
  solid: number;
}

export interface ShuffleFollowerPose {
  hidden: boolean;
  x: number;
  y: number;
  roll: number;
  scale: number;
  alpha: number;
}

export function shuffleFollowerPose({
  progress,
  offset,
  slot,
  count,
  itemDelay,
  startX,
  startY,
  startScale,
  startTilt,
  itemWidth,
  parentX,
  parentY,
  parentSize,
  baseAlpha,
  solid,
}: ShuffleFollowerParams): ShuffleFollowerPose {
  const rank = count > 1 ? slot / (count - 1) : 0;
  const fanPos = count > 1 ? rank * 2 - 1 : 0;
  const approach = ease(progress - itemDelay * .6, 0, .24 + .04 * rank);
  const tuckEnd = .33 + .012 * Math.abs(offset) + .052 * rank;
  const tuck = ease(progress, tuckEnd - .16, tuckEnd);

  if (tuck >= 1) {
    return { hidden: true, x: parentX, y: parentY, roll: 0, scale: 0, alpha: 0 };
  }

  const reach = parentSize * (1 - tuck);
  const riffleSlide = Math.sin(tuck * Math.PI) * .14 * parentSize * (fanPos || (slot % 2 ? 1 : -1));
  const fanX = parentX + fanPos * reach * .42 + riffleSlide;
  const fanY = parentY + ((slot - (count - 1) / 2) * .08 + .08 * Math.abs(fanPos)) * reach;
  const x = startX + (fanX - startX) * approach;
  const y = startY + (fanY - startY) * approach;
  const fanTilt = fanPos * 14 * (1 - tuck);
  const roll = startTilt * (1 - approach) + fanTilt * approach;
  const targetScale = (.82 + (.62 - .82) * tuck) * parentSize / itemWidth;
  const scale = startScale + (targetScale - startScale) * approach;
  const alpha = (baseAlpha + (1 - baseAlpha) * solid) * (1 - ease(tuck, .55, 1));

  return { hidden: false, x, y, roll, scale, alpha };
}
