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
