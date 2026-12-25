import type { RefObject } from 'react';
import { Link } from 'react-router-dom';

const LINEUP = [
  { id: 1, width: 652, height: 723 },
  { id: 2, width: 720, height: 654 },
  { id: 3, width: 594, height: 1192 },
  { id: 4, width: 466, height: 607 },
  { id: 5, width: 719, height: 762 },
  { id: 6, width: 555, height: 643 },
  { id: 7, width: 578, height: 675 },
  { id: 8, width: 589, height: 656 },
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
