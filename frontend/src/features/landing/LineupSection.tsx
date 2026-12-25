import type { RefObject } from 'react';
import { Link } from 'react-router-dom';

const LINEUP = [
  { id: 1, width: 462, height: 513 },
  { id: 2, width: 413, height: 375 },
  { id: 3, width: 389, height: 781 },
  { id: 4, width: 362, height: 472 },
  { id: 5, width: 470, height: 498 },
  { id: 6, width: 284, height: 329 },
  { id: 7, width: 449, height: 524 },
  { id: 8, width: 380, height: 423 },
] as const;

export function LineupSection({
  isEnterAside,
  lineupRef,
}: {
  isEnterAside: boolean;
  lineupRef: RefObject<HTMLElement | null>;
}) {
  return (
    <>
      <div id="lineup" className="end">
        <h2 className="big">
          <span>剩下的奶蛙图片，</span>
          <span>都等着你来探索！</span>
        </h2>
      </div>
      <Link className="pill enter" data-aside={isEnterAside} to="/login">
        进入档案馆
      </Link>
      <section ref={lineupRef} className="lineup" aria-label="奶蛙合影">
        <div className="lineup-row" aria-hidden="true">
          {LINEUP.map(({ id, width, height }) => (
            <div key={id} className={`lineup-${id}`}>
              <img src={`/images/lineup-${id}.webp`} alt="" width={width} height={height} />
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
