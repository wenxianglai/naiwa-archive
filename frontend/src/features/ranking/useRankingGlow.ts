// 领奖台背后的流动光效。鼠标移到前三名的照片或台阶上时，亮起这一名的颜色。移开后淡出。
// 手机上给前三名点赞时亮起，点别的地方或者开始滚动时熄灭。
// 流动的画面由 hazeglow（https://hazeglow.dev）画，浏览器要能用显卡画图（WebGL2）。
// 画不了的时候，只显示 ranking.css 里的渐变色
import type { RefObject } from 'react';
import { useCallback, useEffect, useRef } from 'react';
import { createRenderer, type GradientConfig } from 'hazeglow/core';

export type MedalRank = 1 | 2 | 3;

// 每一名的颜色：高明度画廊光晕，衬托纯白画布与 #F5C518 强调色，避免发暗影响文字可读性
const GLOW_COLORS: Record<MedalRank, readonly [string, string, string, string, string]> = {
  1: ['#ffffff', '#fde047', '#f5c518', '#fef08a', '#fbbf24'],
  2: ['#ffffff', '#e2e8f0', '#cbd5e1', '#dbeafe', '#94a3b8'],
  3: ['#ffffff', '#fed7aa', '#fdba74', '#ffedd5', '#f5b084'],
};

// 光晕水平中心跟着领奖台位置平滑滑移（第二名在左，第一名居中，第三名在右）
const RANK_CENTER_X: Record<MedalRank, number> = {
  1: 0.5,
  2: 0.32,
  3: 0.68,
};

// 光的形状和动作。在 https://hazeglow.dev/generator 里调好，把 JSON 复制过来，
// 再去掉其中的 palette、background 和 center，因为颜色与横向位置由上面决定
const GLOW_SETTINGS: Omit<GradientConfig, 'background' | 'palette' | 'center'> = {
  version: 1,
  seed: 4,
  shape: 'blob',
  size: [0.92, 0.58],
  roundness: 0.72,
  softness: 0.65,
  rotation: 0,
  rampDirection: 0.35,
  angle: 90,
  warp: 0.22,
  warpScale: 1.1,
  mesh: [], // 只有 shape 是 'mesh' 时才用到，但不能删
  grain: 0.16,
  motion: 'flow',
  speed: 1.25,
  loop: 0,
  hover: 0,
  hoverMode: 'pull',
  effect: 'none',
  effectSize: 32,
  effectAmount: 0.5,
};

type RgbTriple = readonly [number, number, number];

// '#fef08a' 和 [254, 240, 138] 互相转换。颜色过渡时要用数字计算
const toNumbers = (hex: string): RgbTriple => [
  parseInt(hex.slice(1, 3), 16),
  parseInt(hex.slice(3, 5), 16),
  parseInt(hex.slice(5, 7), 16),
];

const toHex = (numbers: RgbTriple): string =>
  '#' + numbers.map((n) => Math.max(0, Math.min(255, Math.round(n))).toString(16).padStart(2, '0')).join('');

export function useRankingGlow(glowRef: RefObject<HTMLDivElement | null>) {
  const controllerRef = useRef<{ show: (rank: MedalRank) => void; hide: () => void }>({
    show: () => {},
    hide: () => {},
  });

  useEffect(() => {
    const glow = glowRef.current;
    if (!glow) return;

    // 动画加载好以后才有
    let animation: { play: (rank: MedalRank) => void; stop: () => void } | null = null;
    const lessMotion = window.matchMedia('(prefers-reduced-motion: reduce)');
    let activeRank: MedalRank | null = null;
    let timer = 0;
    let disposed = false;

    function show(rank: MedalRank) {
      window.clearTimeout(timer);
      activeRank = rank;
      glow!.dataset.rank = String(rank);
      glow!.classList.add('shown');
      if (animation) animation.play(rank);
    }

    // 等 60 毫秒再淡出。指针从照片移到台阶，或者移到旁边一名时，光效不会断
    function hide() {
      window.clearTimeout(timer);
      activeRank = null;
      if (lessMotion.matches) {
        glow!.classList.remove('shown');
        animation?.stop();
        return;
      }
      timer = window.setTimeout(() => {
        glow!.classList.remove('shown');
        // 淡出要 320 毫秒（见 ranking.css），以后再停止
        if (animation) timer = window.setTimeout(animation.stop, 340);
      }, 60);
    }

    controllerRef.current = { show, hide };

    function syncMotion() {
      animation?.stop();
      if (activeRank !== null) animation?.play(activeRank);
      else if (lessMotion.matches) hide();
    }
    lessMotion.addEventListener('change', syncMotion);

    // 手指开始滚动页面。光亮着时，榜单里的灰字看不清
    window.addEventListener('pointercancel', hide);

    let cleanupWebgl: (() => void) | undefined;

    (async () => {
      try {
        const canvas = document.createElement('canvas');
        const renderer = createRenderer(canvas);
        if (!renderer || !(await renderer.ready)) {
          throw new Error('WebGL2 unavailable');
        }
        if (disposed) {
          renderer.dispose();
          return;
        }

        let colors: RgbTriple[] = GLOW_COLORS[1].map(toNumbers); // 现在的颜色
        let target: RgbTriple[] = colors; // 要变成的颜色
        let centerX = RANK_CENTER_X[1]; // 现在的横向中心
        let targetCenterX = centerX; // 要滑向的横向中心
        let time = 0; // 播放到第几秒
        let lastFrame = 0; // 上一帧是什么时候画的
        let nextFrame = 0; // 0 表示没有在播放

        function draw() {
          const hexes = colors.map(toHex);
          const [background, ...palette] = hexes;
          renderer!.render({ ...GLOW_SETTINGS, center: [centerX, 0.36], background, palette }, time);
        }

        function animate(now: number) {
          // 最多算 0.1 秒，因为停了一阵再播放时，上一帧可能是很久以前画的
          const seconds = lastFrame ? Math.min((now - lastFrame) / 1000, 0.1) : 0;
          const mix = 1 - Math.exp(-6 * seconds);
          lastFrame = now;
          time += seconds * GLOW_SETTINGS.speed;
          centerX += (targetCenterX - centerX) * mix;
          colors = colors.map((color, i) => [
            color[0] + (target[i][0] - color[0]) * mix,
            color[1] + (target[i][1] - color[1]) * mix,
            color[2] + (target[i][2] - color[2]) * mix,
          ]);
          draw();
          nextFrame = requestAnimationFrame(animate);
        }

        glow.append(canvas);
        // 画布的像素数跟着窗口大小和屏幕的清晰度变，最多两倍
        const resizeObserver = new ResizeObserver(() => {
          const scale = Math.min(window.devicePixelRatio || 1, 2);
          renderer.resize(Math.max(1, Math.round(glow.clientWidth * scale)), Math.max(1, Math.round(glow.clientHeight * scale)));
          draw();
        });
        resizeObserver.observe(glow);

        animation = {
          play(rank) {
            target = GLOW_COLORS[rank].map(toNumbers);
            targetCenterX = RANK_CENTER_X[rank];
            if (nextFrame) return;
            colors = target;
            centerX = targetCenterX;
            lastFrame = 0;
            if (lessMotion.matches) draw();
            else nextFrame = requestAnimationFrame(animate);
          },
          stop() {
            cancelAnimationFrame(nextFrame);
            nextFrame = 0;
          },
        };

        // 加载好以前，鼠标就已经停在领奖台上了
        if (activeRank !== null) animation.play(activeRank);

        cleanupWebgl = () => {
          cancelAnimationFrame(nextFrame);
          resizeObserver.disconnect();
          canvas.remove();
          renderer.dispose();
        };
      } catch (error) {
        console.warn('光效动画不可用，只显示渐变色：', error);
      }
    })();

    return () => {
      disposed = true;
      window.clearTimeout(timer);
      lessMotion.removeEventListener('change', syncMotion);
      window.removeEventListener('pointercancel', hide);
      cleanupWebgl?.();
    };
  }, [glowRef]);

  return {
    show: useCallback((rank: MedalRank) => controllerRef.current.show(rank), []),
    hide: useCallback(() => controllerRef.current.hide(), []),
  };
}
