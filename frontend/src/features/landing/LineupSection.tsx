import { Link } from 'react-router-dom';
import { Artwork } from '../../components/Artwork';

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

// 合影是最后一节。标题、按钮和一排奶蛙不包在一起，因为手机上按钮要一直停在屏幕底部，经过前面的每一节
export function LineupSection() {
  return (
    <>
      <div id="lineup" className="end">
        <h2 className="big">
          <span>剩下的奶蛙图片，</span>
          <span>都等着你来探索！</span>
        </h2>
      </div>
      <Link className="pill solid enter" to="/explore">
        进入档案馆
      </Link>
      <section className="lineup" aria-label="奶蛙合影">
        <div className="lineup-row" aria-hidden="true">
          {LINEUP.map(({ id, width, height }) => (
            <div key={id} className={`lineup-${id}`}>
              <Artwork loading="lazy" src={`/images/lineup-${id}.webp`} alt="" width={width} height={height} />
            </div>
          ))}
        </div>
      </section>
    </>
  );
}
