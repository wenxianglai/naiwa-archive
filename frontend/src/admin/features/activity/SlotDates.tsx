import type { Period } from './activity';
import { shortDate } from './activity';

/** 每一格下面的日期。30 天时写不下，从今天往回每 5 天写一个 */
export function SlotDates({ period }: { period: Period }) {
  const { first, days, slotDays } = period;
  const length = days / slotDays;
  return (
    <div className="days" data-slot-days={slotDays} aria-hidden="true">
      {Array.from({ length }, (_, slot) => (
        <span key={slot}>
          {slotDays === 1 && slot === length - 1 ? '今天' :
            (slot === 0 || length <= 12 || (length - 1 - slot) % 5 === 0) && shortDate(first + slot * slotDays)}
        </span>
      ))}
    </div>
  );
}
