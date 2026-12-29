// 分类圆环空闲与切换时的三维叠牌、连续波浪洗牌、弧线切牌与扇形发牌轨迹。

export const SHUFFLE_INITIAL_DELAY_MS = 1000;
export const SHUFFLE_CRUISE_MS = 2000;
export const SHUFFLE_GATHER_MS = 620;
export const SHUFFLE_HOLD_MS = 120;
export const SHUFFLE_RIFFLE_MS = 640;
export const SHUFFLE_CUT_MS = 540;
export const SHUFFLE_DEAL_MS = 660;
export const SHUFFLE_CYCLE_MS = SHUFFLE_GATHER_MS + SHUFFLE_HOLD_MS + SHUFFLE_RIFFLE_MS + SHUFFLE_CUT_MS + SHUFFLE_DEAL_MS;
export const SHUFFLE_UNWIND_MS = 280;

export const SWITCH_GATHER_MS = 320;
export const SWITCH_RIFFLE_MS = 380;
export const SWITCH_DEAL_MS = 380;
export const SWITCH_SWAP_MS = 500;
export const SWITCH_SHUFFLE_MS = SWITCH_GATHER_MS + SWITCH_RIFFLE_MS + SWITCH_DEAL_MS;

const STACK_YAW = -10;
const BASE_CARD_WIDTH = 196;

export interface CardPose {
  orbitYaw: number;
  x: number;
  y: number;
  z: number;
  cardYaw: number;
  roll: number;
}

const mix = (from: number, to: number, t: number) => from + (to - from) * t;

function clamp01(t: number): number {
  return Math.max(0, Math.min(1, t));
}

function easeInOutSine(t: number): number {
  return 0.5 - 0.5 * Math.cos(Math.PI * clamp01(t));
}

function easeOutCubic(t: number): number {
  const x = 1 - clamp01(t);
  return 1 - x * x * x;
}

function spanProgress(value: number, start: number, end: number): number {
  if (end <= start) return value >= end ? 1 : 0;
  return clamp01((value - start) / (end - start));
}

function lerpCardPose(from: CardPose, to: CardPose, u: number): CardPose {
  return {
    orbitYaw: mix(from.orbitYaw, to.orbitYaw, u),
    x: mix(from.x, to.x, u),
    y: mix(from.y, to.y, u),
    z: mix(from.z, to.z, u),
    cardYaw: mix(from.cardYaw, to.cardYaw, u),
    roll: mix(from.roll, to.roll, u),
  };
}

/** 将任意角度归一化到 (-180, 180]。 */
export function normalizeAngle(degrees: number): number {
  let angle = ((degrees + 180) % 360 + 360) % 360 - 180;
  if (angle <= -180) angle += 360;
  return angle === 0 ? 0 : angle;
}

/** 按当前圆环朝向排序，返回每张卡在叠牌中的前后序号（0 最靠前）。 */
export function computeStackRanks(cardCount: number, ringAngle: number): number[] {
  const step = 360 / Math.max(1, cardCount);
  const order = Array.from({ length: cardCount }, (_, index) => ({
    index,
    distance: Math.abs(normalizeAngle(index * step + ringAngle)),
  })).sort((a, b) => a.distance - b.distance || a.index - b.index);

  const ranks = new Array<number>(cardCount);
  order.forEach(({ index }, rank) => {
    ranks[index] = rank;
  });
  return ranks;
}

/** 返回卡片在普通圆环上的基准姿态。 */
export function ringCardPose(index: number, cardCount: number, depth: number): CardPose {
  return {
    orbitYaw: index * (360 / Math.max(1, cardCount)),
    x: 0,
    y: 0,
    z: depth,
    cardYaw: 0,
    roll: 0,
  };
}

function stackZ(slot: number, depth: number): number {
  return depth * 0.62 - slot * (depth * 0.022);
}

function stackJitterX(slot: number, cardWidth: number): number {
  return Math.sin(slot * 2.37 + 0.6) * 2.5 * (cardWidth / BASE_CARD_WIDTH);
}

function stackJitterY(slot: number, cardWidth: number): number {
  return Math.cos(slot * 1.91 + 0.3) * 2.0 * (cardWidth / BASE_CARD_WIDTH);
}

function stackJitterRoll(slot: number): number {
  return Math.sin(slot * 2.83 - 0.5) * 2.2;
}

function stackPose(
  faceAngle: number,
  slot: number,
  depth: number,
  cardWidth: number,
): CardPose {
  return {
    orbitYaw: faceAngle,
    x: stackJitterX(slot, cardWidth),
    y: stackJitterY(slot, cardWidth),
    z: stackZ(slot, depth),
    cardYaw: STACK_YAW,
    roll: stackJitterRoll(slot),
  };
}

function riffleWavePose(
  gatherTarget: CardPose,
  riffleTarget: CardPose,
  faceAngle: number,
  rank: number,
  cardCount: number,
  cardWidth: number,
  packet: number,
  p: number,
): CardPose {
  // 单条连续波浪：分堆弹出与交错回叠自然衔接，顶点不停顿。
  const splitOut = easeOutCubic(clamp01(p / 0.42));
  const interleaveStart = 0.36 + (cardCount - 1 - rank) * 0.026;
  const returnIn = easeInOutSine(clamp01((p - interleaveStart) / 0.40));
  const wave = splitOut * (1 - returnIn);
  const zBlend = easeInOutSine(clamp01((p - 0.30) / 0.55));
  return {
    orbitYaw: faceAngle,
    x: mix(gatherTarget.x, riffleTarget.x, returnIn) + packet * cardWidth * 0.56 * wave,
    y: mix(gatherTarget.y, riffleTarget.y, returnIn) - cardWidth * 0.055 * wave - Math.sin(returnIn * Math.PI) * cardWidth * 0.03,
    z: mix(gatherTarget.z, riffleTarget.z, zBlend),
    cardYaw: STACK_YAW - packet * 13 * wave,
    roll: mix(gatherTarget.roll, riffleTarget.roll, returnIn) + packet * 8.5 * wave,
  };
}

export interface CardShuffleParams {
  index: number;
  rank: number;
  cardCount: number;
  ringAngle: number;
  depth: number;
  cardWidth: number;
  elapsedMs: number;
}

/** 计算单张卡在完整洗牌周期内 elapsedMs 时刻的姿态。 */
export function cardShufflePose({
  index,
  rank,
  cardCount,
  ringAngle,
  depth,
  cardWidth,
  elapsedMs,
}: CardShuffleParams): CardPose {
  const rest = ringCardPose(index, cardCount, depth);
  if (elapsedMs <= 0 || elapsedMs >= SHUFFLE_CYCLE_MS) {
    return rest;
  }

  const baseAngle = rest.orbitYaw;
  const rel = normalizeAngle(baseAngle + ringAngle);
  // 沿最短角路径旋向正前方，确保叠牌始终正对观众。
  const faceAngle = baseAngle - rel;
  const gatherTarget = stackPose(faceAngle, rank, depth, cardWidth);
  const sweepWeight = Math.abs(rel) / 180;
  const bankSign = rel === 0 ? 0 : Math.sign(rel);

  // 阶段 1：带弧度与倾斜合拢成正对观众的三维牌叠
  if (elapsedMs < SHUFFLE_GATHER_MS) {
    const start = rank * 12;
    const u = easeInOutSine(spanProgress(elapsedMs, start, start + 480));
    const arc = Math.sin(u * Math.PI);
    const pose = lerpCardPose(rest, gatherTarget, u);
    pose.z += arc * depth * 0.055 * sweepWeight;
    pose.roll += -bankSign * arc * 6;
    return pose;
  }

  // 阶段 1B：短暂停顿，让观众看清整叠正对的牌
  const holdEnd = SHUFFLE_GATHER_MS + SHUFFLE_HOLD_MS;
  if (elapsedMs < holdEnd) {
    return gatherTarget;
  }

  const riffleSlot = Math.min(cardCount - 1, Math.floor(rank / 2) * 2 + (1 - (rank % 2)));
  const riffleTarget = stackPose(faceAngle, riffleSlot, depth, cardWidth);

  // 阶段 2A：左右分堆再交错叠回中间（连续波浪，无顶点停顿）
  const riffleEnd = holdEnd + SHUFFLE_RIFFLE_MS;
  if (elapsedMs < riffleEnd) {
    const p = (elapsedMs - holdEnd) / SHUFFLE_RIFFLE_MS;
    const packet = rank % 2 === 0 ? -1 : 1;
    return riffleWavePose(gatherTarget, riffleTarget, faceAngle, rank, cardCount, cardWidth, packet, p);
  }

  const half = Math.floor(cardCount / 2);
  const cutSlot = (riffleSlot + half) % cardCount;
  const cutTarget = stackPose(faceAngle, cutSlot, depth, cardWidth);

  // 阶段 2B：连续弧线过手切牌，前半叠流畅绕后、后半叠微移让位
  const cutEnd = riffleEnd + SHUFFLE_CUT_MS;
  if (elapsedMs < cutEnd) {
    const p = (elapsedMs - riffleEnd) / SHUFFLE_CUT_MS;
    const arc = Math.sin(Math.PI * easeInOutSine(p));
    const zBlend = easeInOutSine(p);
    const inFrontHalf = riffleSlot < half;
    const pose = lerpCardPose(riffleTarget, cutTarget, zBlend);
    if (inFrontHalf) {
      pose.x += cardWidth * 0.64 * arc;
      pose.y -= cardWidth * 0.14 * arc;
      pose.cardYaw = STACK_YAW - 7 * arc;
      pose.roll += 9.5 * arc;
    } else {
      pose.x -= cardWidth * 0.20 * arc;
    }
    return pose;
  }

  // 阶段 3：带轻盈上浮与反向倾斜扇形发回圆环
  const dealElapsed = elapsedMs - cutEnd;
  const start = cutSlot * 16;
  const u = easeInOutSine(spanProgress(dealElapsed, start, start + 500));
  const arc = Math.sin(u * Math.PI);
  const pose = lerpCardPose(cutTarget, rest, u);
  pose.y -= arc * cardWidth * 0.06;
  pose.z += arc * depth * 0.03 * sweepWeight;
  pose.roll += bankSign * arc * 5.5;
  return pose;
}

export interface CardSwitchShuffleParams extends CardShuffleParams {
  direction?: number;
  fromPose?: CardPose;
}

/** 计算分类切换时单张卡的叠牌洗牌换图姿态（在连续洗牌中段切图）。 */
export function cardSwitchShufflePose({
  index,
  rank,
  cardCount,
  ringAngle,
  depth,
  cardWidth,
  elapsedMs,
  direction = 1,
  fromPose,
}: CardSwitchShuffleParams): CardPose {
  const rest = ringCardPose(index, cardCount, depth);
  const startPose = fromPose ?? rest;
  if (elapsedMs <= 0) {
    return startPose;
  }
  if (elapsedMs >= SWITCH_SHUFFLE_MS) {
    return rest;
  }

  const rel = normalizeAngle(rest.orbitYaw + ringAngle);
  const faceAngle = rest.orbitYaw - rel;
  const gatherTarget = stackPose(faceAngle, rank, depth, cardWidth);
  const sweepWeight = Math.abs(rel) / 180;
  const bankSign = rel === 0 ? 0 : Math.sign(rel);

  // 阶段 1：顺畅合拢成正对观众的三维牌叠
  if (elapsedMs < SWITCH_GATHER_MS) {
    const start = rank * 7;
    const u = easeInOutSine(spanProgress(elapsedMs, start, start + 245));
    const arc = Math.sin(u * Math.PI);
    const pose = lerpCardPose(startPose, gatherTarget, u);
    pose.z += arc * depth * 0.05 * sweepWeight;
    pose.roll += -bankSign * arc * 6;
    return pose;
  }

  const riffleSlot = Math.min(cardCount - 1, Math.floor(rank / 2) * 2 + (1 - (rank % 2)));
  const riffleTarget = stackPose(faceAngle, riffleSlot, depth, cardWidth);

  // 阶段 2：连续波浪左右分堆交错洗牌，中段无缝切换为新合集图片
  const riffleEnd = SWITCH_GATHER_MS + SWITCH_RIFFLE_MS;
  if (elapsedMs < riffleEnd) {
    const p = (elapsedMs - SWITCH_GATHER_MS) / SWITCH_RIFFLE_MS;
    const packet = (rank % 2 === 0 ? -1 : 1) * (direction >= 0 ? 1 : -1);
    return riffleWavePose(gatherTarget, riffleTarget, faceAngle, rank, cardCount, cardWidth, packet, p);
  }

  // 阶段 3：带轻盈弧度与倾斜扇形发回新合集的圆环
  const dealElapsed = elapsedMs - riffleEnd;
  const start = riffleSlot * 9;
  const u = easeInOutSine(spanProgress(dealElapsed, start, start + 290));
  const arc = Math.sin(u * Math.PI);
  const pose = lerpCardPose(riffleTarget, rest, u);
  pose.y -= arc * cardWidth * 0.06;
  pose.z += arc * depth * 0.03 * sweepWeight;
  pose.roll += bankSign * arc * 5.5;
  return pose;
}

/** 单次缓动插值两个姿态，用于悬停/拖拽时的柔和还原。 */
export function interpolateCardPose(from: CardPose, to: CardPose, t: number): CardPose {
  return lerpCardPose(from, to, easeInOutSine(t));
}

/** 格式化为卡片容器的 3D transform 字符串。 */
export function formatCardTransform(pose: CardPose): string {
  return `rotateY(${pose.orbitYaw.toFixed(3)}deg) translate3d(${pose.x.toFixed(2)}px, ${pose.y.toFixed(2)}px, ${pose.z.toFixed(2)}px) rotateY(${pose.cardYaw.toFixed(3)}deg) rotateZ(${pose.roll.toFixed(2)}deg)`;
}
