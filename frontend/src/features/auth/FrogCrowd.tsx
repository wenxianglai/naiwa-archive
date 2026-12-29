// 登录页和注册页四周的九只奶蛙。它们会看着指针和正在填的字，填密码时闭上眼，没事时眨眨眼、四处张望。
// 位置和动画在 login.css 里，这里把它们画出来，再转动眼睛。
//
// 每只奶蛙有两张图片：blue.webp 是身体，眼睛里没有画瞳孔。blue-lids.webp 是眼皮，闭眼时落下来盖住眼睛。
// 瞳孔和睫毛用 SVG 画
import type { CSSProperties, RefObject } from 'react';
import { forwardRef, useEffect, useImperativeHandle, useRef, useState } from 'react';
import { Artwork } from '../../components/Artwork';

// 下面的数字是在图片上量出来的，单位是图片的像素。两只眼睛从左到右写
interface EyeSpec {
  readonly x: number;
  readonly y: number;
  readonly rx: number;
  readonly ry: number;
  readonly tilt: number;
  /** 皮肤的颜色，从上到下渐变 */
  readonly skin: readonly [string, string];
}

interface PupilSpec {
  readonly x: number;
  readonly y: number;
  readonly rx: number;
  readonly ry: number;
  /** 瞳孔最多能移开多远 */
  readonly reach: number;
}

interface FrogSpec {
  readonly name: string;
  readonly width: number;
  readonly height: number;
  readonly eyes: readonly [EyeSpec, EyeSpec];
  readonly pupils: readonly [PupilSpec, PupilSpec];
  /** 不写就是黑色 */
  readonly pupilColor?: string;
  /** 眼皮图片放在哪里 */
  readonly lids: { readonly x: number; readonly y: number; readonly width: number; readonly height: number };
  /** 睫毛，闭上眼才看得到 */
  readonly lash: { readonly color: string; readonly width: number };
}

const FROGS: readonly FrogSpec[] = [
  {
    name: 'blue',
    width: 586,
    height: 582,
    eyes: [
      { x: 139.7, y: 105.6, rx: 14, ry: 28, tilt: -10, skin: ['#48B2D0', '#42A3C1'] },
      { x: 258.8, y: 73.9, rx: 27, ry: 29, tilt: 0, skin: ['#4BCBEF', '#33B2E3'] },
    ],
    pupils: [
      { x: 139.7, y: 112.6, rx: 10, ry: 14.5, reach: 2.5 },
      { x: 260.3, y: 78.4, rx: 15, ry: 15.5, reach: 7 },
    ],
    lids: { x: 105, y: 22, width: 203, height: 132 },
    lash: { color: '#0B3A66', width: 4 },
  },
  {
    name: 'void',
    width: 726,
    height: 603,
    eyes: [
      { x: 419.5, y: 141.5, rx: 33, ry: 35, tilt: 0, skin: ['#090B18', '#090B18'] },
      { x: 550, y: 144.5, rx: 11.5, ry: 30, tilt: 10, skin: ['#090B18', '#090B18'] },
    ],
    pupils: [
      { x: 419.5, y: 141.5, rx: 5, ry: 5, reach: 15 },
      { x: 550, y: 144.5, rx: 3.4, ry: 5, reach: 4 },
    ],
    pupilColor: '#FFFFFF',
    lids: { x: 364, y: 84, width: 219, height: 115 },
    lash: { color: '#E8ECFF', width: 4.6 },
  },
  {
    name: 'zongzi',
    width: 760,
    height: 719,
    eyes: [
      { x: 341.3, y: 76, rx: 30.5, ry: 29.5, tilt: 0, skin: ['#F9D542', '#F4C92B'] },
      { x: 480.2, y: 70.2, rx: 20, ry: 32, tilt: -20, skin: ['#F2C936', '#EEC231'] },
    ],
    pupils: [
      { x: 341.3, y: 78.2, rx: 16, ry: 17.5, reach: 8 },
      { x: 486.2, y: 72.7, rx: 12, ry: 19, reach: 2.5 },
    ],
    lids: { x: 288, y: 17, width: 236, height: 111 },
    lash: { color: '#3A3318', width: 4.6 },
  },
  {
    name: 'apple',
    width: 731,
    height: 752,
    eyes: [
      { x: 251.3, y: 279.5, rx: 47, ry: 57, tilt: 30, skin: ['#EFD269', '#E6BF54'] },
      { x: 492.6, y: 279.6, rx: 47, ry: 57, tilt: -30, skin: ['#ECCB66', '#E2B752'] },
    ],
    pupils: [
      { x: 248.9, y: 286.3, rx: 25.5, ry: 30, reach: 14 },
      { x: 496.3, y: 287.6, rx: 25.5, ry: 29.5, reach: 14 },
    ],
    lids: { x: 179, y: 202, width: 386, height: 155 },
    lash: { color: '#4A1418', width: 4.6 },
  },
  {
    name: 'mouse',
    width: 578,
    height: 675,
    eyes: [
      { x: 183.8, y: 168.1, rx: 26, ry: 31.5, tilt: 35, skin: ['#ECE585', '#D3C064'] },
      { x: 321.2, y: 169.4, rx: 25.5, ry: 31.5, tilt: -28, skin: ['#F3E689', '#D9C96D'] },
    ],
    pupils: [
      { x: 182.8, y: 172.4, rx: 14.5, ry: 16, reach: 8 },
      { x: 322.7, y: 173.4, rx: 14.5, ry: 16, reach: 8 },
    ],
    lids: { x: 144, y: 128, width: 216, height: 80 },
    lash: { color: '#3A3318', width: 4 },
  },
  {
    name: 'rooster',
    width: 652,
    height: 723,
    eyes: [
      { x: 443.7, y: 156.3, rx: 29.8, ry: 28, tilt: 0, skin: ['#ECDF88', '#CEB763'] },
      { x: 553.6, y: 158.2, rx: 10.5, ry: 27, tilt: -17, skin: ['#E2D68E', '#DAC97A'] },
    ],
    pupils: [
      { x: 444.2, y: 159.3, rx: 15.5, ry: 15.5, reach: 9 },
      { x: 556.8, y: 161.2, rx: 7, ry: 14.5, reach: 2.5 },
    ],
    lids: { x: 406, y: 119, width: 184, height: 76 },
    lash: { color: '#3A3318', width: 4.6 },
  },
  {
    name: 'egg',
    width: 555,
    height: 643,
    eyes: [
      { x: 187.5, y: 123.3, rx: 31.5, ry: 35.5, tilt: 25, skin: ['#F2DA8E', '#E4C878'] },
      { x: 365.6, y: 124.3, rx: 33, ry: 35.5, tilt: -25, skin: ['#EBCF81', '#DFB96B'] },
    ],
    pupils: [
      { x: 184.5, y: 124.8, rx: 15.5, ry: 17.5, reach: 11 },
      { x: 366.6, y: 125.3, rx: 16, ry: 17.5, reach: 11 },
    ],
    lids: { x: 143, y: 78, width: 266, height: 90 },
    lash: { color: '#3A3318', width: 4 },
  },
  {
    name: 'pink',
    width: 748,
    height: 843,
    eyes: [
      { x: 300.3, y: 71.6, rx: 26, ry: 26, tilt: 0, skin: ['#D4A3B3', '#B6808E'] },
      { x: 418.1, y: 74.8, rx: 14, ry: 26.6, tilt: -8, skin: ['#D6A4B3', '#C18C99'] },
    ],
    pupils: [
      { x: 299, y: 75.6, rx: 14, ry: 15, reach: 7 },
      { x: 423.1, y: 78.8, rx: 9.5, ry: 15.5, reach: 2 },
    ],
    lids: { x: 252, y: 23, width: 201, height: 99 },
    lash: { color: '#4A1418', width: 4.6 },
  },
  {
    name: 'classic',
    width: 466,
    height: 607,
    eyes: [
      { x: 144.8, y: 109.7, rx: 32, ry: 41, tilt: 20, skin: ['#FBF7A0', '#EDD283'] },
      { x: 323.5, y: 109.6, rx: 32, ry: 41, tilt: -20, skin: ['#FDF79E', '#EBD481'] },
    ],
    pupils: [
      { x: 143.1, y: 112.7, rx: 22.5, ry: 26.5, reach: 8 },
      { x: 325.5, y: 112.6, rx: 22.5, ry: 26.5, reach: 8 },
    ],
    lids: { x: 93, y: 58, width: 281, height: 102 },
    lash: { color: '#3A3318', width: 4 },
  },
];

const round1 = (value: number): number => Math.round(value * 10) / 10;

function FrogEye({ frog, side }: { frog: FrogSpec; side: 0 | 1 }) {
  const { name, lids, lash, pupilColor = '#0B0B0C' } = frog;
  const { x, y, rx, ry, tilt, skin } = frog.eyes[side];
  const pupil = frog.pupils[side];
  const id = `${name}-${side}`;

  // 眼皮要比眼睛大一圈才盖得住。侧着脸的那只眼睛很窄，大太多会超出脸的边缘
  const grow = rx < 12 ? 1.12 : 1 + 5.5 / rx;
  // 睁开眼时，眼皮往上收起多远
  const travel = round1(lids.y + lids.height + 3 - (y - ry * grow));

  return (
    <>
      <clipPath id={`eye-${id}`}>
        <ellipse cx={x} cy={y} rx={rx} ry={ry} transform={`rotate(${tilt} ${x} ${y})`} />
      </clipPath>
      <clipPath id={`lid-${id}`}>
        <ellipse cx={x} cy={y} rx={round1(rx * grow)} ry={round1(ry * grow)} transform={`rotate(${tilt} ${x} ${y})`} />
      </clipPath>
      <linearGradient id={`skin-${id}`} x2="0" y2="1">
        <stop offset="0" stopColor={skin[0]} />
        <stop offset="1" stopColor={skin[1]} />
      </linearGradient>

      <g clipPath={`url(#eye-${id})`}>
        <g className="pupil">
          <ellipse cx={pupil.x} cy={pupil.y} rx={round1(pupil.rx + 1.6)} ry={round1(pupil.ry + 1.6)} fill="#FFFFFF" opacity={0.45} />
          <ellipse cx={pupil.x} cy={pupil.y} rx={pupil.rx} ry={pupil.ry} fill={pupilColor} />
          <ellipse
            cx={round1(pupil.x + pupil.rx * 0.36)}
            cy={round1(pupil.y - pupil.ry * 0.46)}
            rx={round1(pupil.rx * 0.25)}
            ry={round1(pupil.ry * 0.2)}
            fill="#FFFFFF"
            opacity={0.72}
          />
        </g>
      </g>
      <g clipPath={`url(#lid-${id})`}>
        <g className="lid" style={{ '--travel': `${travel}px` } as CSSProperties}>
          <rect
            x={round1(x - ry * 1.3)}
            y={round1(y - ry * 1.12)}
            width={round1(ry * 2.6)}
            height={round1(ry * 2.24)}
            fill={`url(#skin-${id})`}
          />
          <image
            href={`/images/${name}-lids.webp`}
            x={lids.x}
            y={lids.y}
            width={lids.width}
            height={lids.height}
            preserveAspectRatio="none"
          />
        </g>
      </g>
      <path
        className="lash"
        d={`M${round1(x - rx * 0.92)} ${round1(y + ry * 0.12)} Q${x} ${round1(y + ry * 0.72)} ${round1(x + rx * 0.92)} ${round1(y + ry * 0.12)}`}
        transform={`rotate(${round1(tilt * 0.4)} ${x} ${y})`}
        stroke={lash.color}
        strokeWidth={lash.width}
      />
    </>
  );
}

const FROG_SETTLE_MS = 480;

export interface FrogCrowdHandle {
  lookAgain: () => void;
  shakeHeads: () => void;
}

export const FrogCrowd = forwardRef<FrogCrowdHandle, { stageRef: RefObject<HTMLElement | null> }>(
  function FrogCrowd({ stageRef }, ref) {
    const layerRef = useRef<HTMLDivElement | null>(null);
    const [blinkingIndex, setBlinkingIndex] = useState<number | null>(null);
    const [closed, setClosed] = useState(false);
    const lookTimerRef = useRef<number>(0);
    const [motion] = useState(() => window.matchMedia('(prefers-reduced-motion: reduce)'));

    const lookAt = (x: number, y: number) => {
      const layer = layerRef.current;
      if (!layer) return;
      FROGS.forEach((frog, i) => {
        const element = layer.children[i] as HTMLElement | undefined;
        const svg = element?.querySelector('svg');
        if (!element || !svg) return;
        const box = svg.getBoundingClientRect();
        const fromCenterX = x - (box.left + box.width / 2);
        const fromCenterY = y - (box.top + box.height / 2);

        // 奶蛙在屏幕上是转过的，瞳孔却按图片原来的方向移动，所以先把这一点转回去
        const turn = (parseFloat(getComputedStyle(element).getPropertyValue('--turn')) * Math.PI) / 180;
        const targetX = fromCenterX * Math.cos(turn) + fromCenterY * Math.sin(turn);
        const targetY = fromCenterY * Math.cos(turn) - fromCenterX * Math.sin(turn);

        const scale = element.offsetWidth / frog.width;
        element.querySelectorAll<SVGGElement>('.pupil').forEach((pupil, side) => {
          const { x: pupilX, y: pupilY, reach } = frog.pupils[side as 0 | 1];
          const dx = targetX - (pupilX - frog.width / 2) * scale;
          const dy = targetY - (pupilY - frog.height / 2) * scale;
          const distance = Math.hypot(dx, dy) || 1;
          // 90px 以外都移到最远，越近移得越少
          const step = (reach * Math.min(1, distance / 90)) / distance;
          pupil.style.transform = `translate(${(dx * step).toFixed(1)}px, ${(dy * step).toFixed(1)}px)`;
        });
      });
    };

    const lookAtMiddle = () => {
      const stage = stageRef.current;
      if (!stage) return;
      const box = stage.getBoundingClientRect();
      lookAt(box.left + box.width / 2, box.top + box.height * 0.45);
    };

    function lookAgain() {
      window.clearTimeout(lookTimerRef.current);
      if (!motion.matches) lookTimerRef.current = window.setTimeout(lookAtMiddle, FROG_SETTLE_MS);
    }

    useImperativeHandle(ref, () => ({
      lookAgain,
      shakeHeads() {
        const layer = layerRef.current;
        if (!layer || motion.matches) return;
        layer.classList.remove('shaking');
        layer.getBoundingClientRect(); // 先算一次样式，动画才会重新播放
        layer.classList.add('shaking');
      },
    }));

    useEffect(() => {
      const stage = stageRef.current;
      if (!stage) return;

      let field: HTMLInputElement | null = null;
      let lastTyped = 0;
      let lastMoved = 0;
      const isHiding = () => field?.id === 'password';

      // 看着输入框里的光标。位置按字数估算，汉字宽 16px，其他字符宽 9px
      function lookAtText(input: HTMLInputElement) {
        const box = input.getBoundingClientRect();
        const textWidth = [...input.value].reduce(
          (sum, char) => sum + (char.charCodeAt(0) > 255 ? 16 : 9),
          0,
        );
        lookAt(box.left + Math.min(16 + textWidth, box.width - 16), box.top + box.height / 2);
      }

      // 正在打字时看着字，停下 1.4 秒后才跟着指针。填密码时一直不看指针
      function followPointer(event: PointerEvent) {
        lastMoved = Date.now();
        const isTyping = field && Date.now() - lastTyped <= 1400;
        if (!isTyping && !isHiding()) lookAt(event.clientX, event.clientY);
      }

      function onFocusIn(event: FocusEvent) {
        const input = event.target instanceof Element ? event.target.closest<HTMLInputElement>('.field') : null;
        field = input;
        setClosed(isHiding());
        if (field && !motion.matches) lookAtText(field);
      }

      function onFocusOut() {
        field = null;
        setClosed(false);
      }

      function onInput(event: Event) {
        if (!(event.target instanceof HTMLInputElement)) return;
        lastTyped = Date.now();
        lookAtText(event.target);
      }

      function lookAround() {
        const box = stage!.getBoundingClientRect();
        lookAt(
          box.left + box.width * (0.1 + Math.random() * 0.8),
          box.top + box.height * (0.15 + Math.random() * 0.5),
        );
      }

      const phoneMedia = window.matchMedia('(max-width: 767px)');
      let blinkTimer = 0;
      let blinkResetTimer = 0;
      let roamTimer = 0;
      const stopTracking = () => {
        window.clearTimeout(lookTimerRef.current);
        window.clearInterval(blinkTimer);
        window.clearTimeout(blinkResetTimer);
        window.clearInterval(roamTimer);
        stage.removeEventListener('pointermove', followPointer);
        stage.removeEventListener('pointerdown', followPointer);
        stage.removeEventListener('input', onInput);
        phoneMedia.removeEventListener('change', lookAgain);
      };

      const syncMotion = () => {
        if (motion.matches) {
          stopTracking();
          setBlinkingIndex(null);
          layerRef.current?.classList.remove('shaking');
          layerRef.current?.querySelectorAll<SVGGElement>('.pupil').forEach((pupil) => {
            pupil.style.removeProperty('transform');
          });
          return;
        }
        stage.addEventListener('pointermove', followPointer);
        stage.addEventListener('pointerdown', followPointer);
        stage.addEventListener('input', onInput);
        phoneMedia.addEventListener('change', lookAgain);
        lookAgain();

        blinkTimer = window.setInterval(() => {
          if (isHiding()) return;
          const idx = Math.floor(Math.random() * FROGS.length);
          setBlinkingIndex(idx);
          window.clearTimeout(blinkResetTimer);
          blinkResetTimer = window.setTimeout(() => setBlinkingIndex(null), 170);
        }, 1500);

        roamTimer = window.setInterval(() => {
          if (!field && Date.now() - lastMoved > 3500) lookAround();
        }, 2600);
      };

      stage.addEventListener('focusin', onFocusIn);
      stage.addEventListener('focusout', onFocusOut);
      motion.addEventListener('change', syncMotion);
      syncMotion();
      return () => {
        stopTracking();
        motion.removeEventListener('change', syncMotion);
        stage.removeEventListener('focusin', onFocusIn);
        stage.removeEventListener('focusout', onFocusOut);
      };
    }, [stageRef, motion]);

    return (
      <div ref={layerRef} className={`frogs${closed ? ' closed' : ''}`} aria-hidden="true">
        {FROGS.map((frog, order) => (
          <div
            key={frog.name}
            className={`frog ${frog.name}${blinkingIndex === order ? ' blinking' : ''}`}
            style={{ '--order': order } as CSSProperties}
          >
            {/* 每一层各管一种动作：turn 转动，rise 出场，hop 登录或注册成功时跳起来，drift 平时飘动 */}
            <div className="turn">
              <div className="rise">
                <div className="hop">
                  <div className="drift">
                    <Artwork
                      src={`/images/${frog.name}.webp`}
                      alt=""
                      width={frog.width}
                      height={frog.height}
                      draggable={false}
                    />
                    <svg viewBox={`0 0 ${frog.width} ${frog.height}`}>
                      <FrogEye frog={frog} side={0} />
                      <FrogEye frog={frog} side={1} />
                    </svg>
                  </div>
                </div>
              </div>
            </div>
          </div>
        ))}
      </div>
    );
  },
);
