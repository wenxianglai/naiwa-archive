// 排行页背景：参考 UNLICENSED 的光学色散光球设计。
// 每个光球由外层柔和光晕与内层液态网格渐变组成，四周保留大面积纯净留白。

interface MeshNode {
  readonly cx: number;
  readonly cy: number;
  readonly r: number;
  readonly fill: string;
}

interface OrbSpec {
  readonly name: 'sunset' | 'cobalt' | 'indigo' | 'coral';
  readonly base: string;
  readonly haloA: string;
  readonly haloB: string;
  readonly nodes: readonly MeshNode[];
}

const ORBS: readonly OrbSpec[] = [
  {
    name: 'sunset',
    base: '#b41b24',
    haloA: '#ffa65c',
    haloB: '#d988f5',
    nodes: [
      { cx: 145, cy: 138, r: 78, fill: '#ffb94e' },
      { cx: 162, cy: 175, r: 84, fill: '#ff631c' },
      { cx: 196, cy: 232, r: 82, fill: '#b41b24' },
      { cx: 256, cy: 252, r: 86, fill: '#5a22e0' },
      { cx: 282, cy: 198, r: 68, fill: '#d94ce6' },
    ],
  },
  {
    name: 'cobalt',
    base: '#2e68ff',
    haloA: '#78caff',
    haloB: '#b98cff',
    nodes: [
      { cx: 138, cy: 212, r: 88, fill: '#4320d8' },
      { cx: 196, cy: 192, r: 84, fill: '#2e68ff' },
      { cx: 256, cy: 148, r: 82, fill: '#67c6ff' },
      { cx: 274, cy: 248, r: 76, fill: '#b2ecff' },
      { cx: 158, cy: 268, r: 78, fill: '#9d5cff' },
    ],
  },
  {
    name: 'indigo',
    base: '#191830',
    haloA: '#8e62ff',
    haloB: '#e0a2ff',
    nodes: [
      { cx: 176, cy: 166, r: 86, fill: '#191830' },
      { cx: 262, cy: 204, r: 78, fill: '#345cff' },
      { cx: 248, cy: 262, r: 82, fill: '#7d38f5' },
      { cx: 184, cy: 276, r: 68, fill: '#c88cff' },
    ],
  },
  {
    name: 'coral',
    base: '#8e1c4a',
    haloA: '#ffb366',
    haloB: '#e882f5',
    nodes: [
      { cx: 256, cy: 146, r: 82, fill: '#ffb544' },
      { cx: 218, cy: 188, r: 88, fill: '#f2491e' },
      { cx: 202, cy: 256, r: 82, fill: '#8e1c4a' },
      { cx: 138, cy: 234, r: 86, fill: '#6324e4' },
      { cx: 134, cy: 178, r: 66, fill: '#e882f5' },
    ],
  },
];

export function RankingMeshBackground() {
  return (
    <div className="ranking-mesh" aria-hidden="true">
      {ORBS.map(({ name, base, haloA, haloB, nodes }) => {
        const clipId = `orb-clip-${name}`;
        const meshBlurId = `orb-mesh-blur-${name}`;
        const bokehId = `orb-bokeh-${name}`;
        const haloBlurId = `orb-halo-blur-${name}`;
        const haloGradId = `orb-halo-grad-${name}`;

        return (
          <svg
            key={name}
            className={`mesh-orb mesh-orb-${name}`}
            viewBox="0 0 400 400"
            fill="none"
          >
            <defs>
              <clipPath id={clipId}>
                <circle cx="200" cy="200" r="116" />
              </clipPath>
              <filter
                id={meshBlurId}
                x="-60%"
                y="-60%"
                width="220%"
                height="220%"
                colorInterpolationFilters="sRGB"
              >
                <feGaussianBlur stdDeviation="28" />
              </filter>
              <filter
                id={bokehId}
                x="-60%"
                y="-60%"
                width="220%"
                height="220%"
                colorInterpolationFilters="sRGB"
              >
                <feGaussianBlur stdDeviation="9.5" />
              </filter>
              <filter
                id={haloBlurId}
                x="-60%"
                y="-60%"
                width="220%"
                height="220%"
                colorInterpolationFilters="sRGB"
              >
                <feGaussianBlur stdDeviation="30" />
              </filter>
              <radialGradient id={haloGradId} cx="50%" cy="50%" r="50%">
                <stop offset="0%" stopColor={haloA} stopOpacity="0.62" />
                <stop offset="56%" stopColor={haloB} stopOpacity="0.46" />
                <stop offset="100%" stopColor={haloB} stopOpacity="0" />
              </radialGradient>
            </defs>

            <g className="orb-halo" filter={`url(#${haloBlurId})`}>
              <circle cx="200" cy="200" r="134" fill={`url(#${haloGradId})`} />
            </g>

            <g filter={`url(#${bokehId})`}>
              <g clipPath={`url(#${clipId})`}>
                <circle cx="200" cy="200" r="122" fill={base} />
                <g className="orb-inner-mesh" filter={`url(#${meshBlurId})`}>
                  {nodes.map((node, index) => (
                    <circle key={index} cx={node.cx} cy={node.cy} r={node.r} fill={node.fill} />
                  ))}
                </g>
              </g>
            </g>
          </svg>
        );
      })}

      <svg className="mesh-grain" aria-hidden="true">
        <filter id="ranking-grain-filter">
          <feTurbulence
            type="fractalNoise"
            baseFrequency="0.78"
            numOctaves="2"
            stitchTiles="stitch"
          />
        </filter>
        <rect width="100%" height="100%" filter="url(#ranking-grain-filter)" />
      </svg>
    </div>
  );
}
