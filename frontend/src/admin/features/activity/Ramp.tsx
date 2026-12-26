/** 说明格子的深浅。颜色在 activity.css 里，按 data-shade 选 */
export function Ramp() {
  return (
    <div className="ramp" aria-hidden="true">
      少
      {[0, 1, 2, 3, 4].map((shade) => (
        <i key={shade} data-shade={shade} />
      ))}
      多
    </div>
  );
}
