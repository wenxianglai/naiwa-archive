// 这一天：一个人在这一天的 24 小时里做的每一件事。
import { LibraryCover } from '../../components/LibraryCover';
import { Link } from 'react-router-dom';
import { Icon } from '../../../components/Icon';
import { nameWith } from '../../data/library';
import { codeOf } from '../../format';
import type { ActionKind, DayAction } from './activity';
import { clock, longDate, placesOf } from './activity';

interface DayTimelineProps {
  /** 这个人近 12 周做的所有事，新的在最后 */
  readonly actions: readonly DayAction[];
  readonly kinds: readonly ActionKind[];
  /** 来过的日子，从早到晚 */
  readonly days: readonly number[];
  readonly day: number;
  readonly onShow: (day: number) => void;
}

export function DayTimeline({ actions, kinds, days, day, onShow }: DayTimelineProps) {
  const at = days.indexOf(day);

  return (
    <section className="section">
      <div className="head">
        <h2 className="title">这一天</h2>
        <div className="step">
          <button
            className="icon-button"
            type="button"
            aria-label="前一次来"
            disabled={at === 0}
            onClick={() => onShow(days[at - 1])}
          >
            <Icon name="chevron-left" />
          </button>
          <b aria-live="polite">{longDate(day)}</b>
          <button
            className="icon-button"
            type="button"
            aria-label="后一次来"
            disabled={at === days.length - 1}
            onClick={() => onShow(days[at + 1])}
          >
            <Icon name="chevron-right" />
          </button>
        </div>
      </div>
      {kinds.map(({ kind, name, icon }) => {
        const own = actions.filter((action) => action.day === day && action.kind === kind);
        const places = placesOf(own.map(({ minute }) => minute));
        return (
          <div className="lane" key={kind}>
            <span className="key" data-kind={kind}>
              <Icon name={icon} />
              {name}
            </span>
            <div className="track">
              {own.map(({ picture, minute }, index) => {
                const text = `${clock(minute)} ${nameWith(picture)}`;
                return (
                  <Link key={index} to={`/pictures/${codeOf(picture)}`} title={text} style={{ left: `${places[index]}%` }}>
                    <LibraryCover picture={picture} alt={text} />
                  </Link>
                );
              })}
            </div>
          </div>
        );
      })}
      <div className="clock" aria-hidden="true">
        <span>0:00</span>
        <span>6:00</span>
        <span>12:00</span>
        <span>18:00</span>
        <span>24:00</span>
      </div>
    </section>
  );
}
