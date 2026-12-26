import type { FocusEvent, MouseEvent, TouchEvent, WheelEvent } from 'react';
import { findPicture, TREND_ROWS } from '../../data/pictures';

/** 让一排话题停在现在的位置，从此由访客自己滑 */
function stopRow(row: HTMLElement) {
  const track = row.firstElementChild;
  if (!(track instanceof HTMLElement) || track.style.animationName === 'none') return;
  const moved = new DOMMatrixReadOnly(getComputedStyle(track).transform).m41;
  track.style.animationName = 'none';
  row.scrollLeft -= moved;
}

const stopOnTouch = (event: TouchEvent<HTMLDivElement>) => stopRow(event.currentTarget);

const stopOnSidewaysWheel = (event: WheelEvent<HTMLDivElement>) => {
  if (Math.abs(event.deltaX) > Math.abs(event.deltaY)) stopRow(event.currentTarget);
};

const stopOnKeyboardFocus = (event: FocusEvent<HTMLDivElement>) => {
  if (!event.target.matches(':focus-visible')) return;
  stopRow(event.currentTarget);
  event.target.scrollIntoView({ block: 'nearest', inline: 'nearest' });
};

// 读屏软件看不到重复的那几遍，所以用鼠标点它们时不移动焦点
const keepFocus = (event: MouseEvent<HTMLButtonElement>) => event.preventDefault();

interface TrendRowsProps {
  /** 选中的话题。空的表示没有选话题 */
  readonly chosen: string;
  /** 页面只显示一部分图片时，两排都停下来 */
  readonly isStill: boolean;
  readonly onChoose: (topic: string, event: MouseEvent) => void;
  /** 点了“全部图片” */
  readonly onShowAll: () => void;
}

/** 趋势：两排自己移动的话题 */
export function TrendRows({ chosen, isStill, onChoose, onShowAll }: TrendRowsProps) {
  return (
    <div className="trends" data-still={isStill}>
      {TREND_ROWS.map((topics) => (
        <div
          key={topics[0].name}
          className="trend-row"
          onTouchStart={stopOnTouch}
          onWheel={stopOnSidewaysWheel}
          onFocus={stopOnKeyboardFocus}
        >
          <div className="trend-track">
            {/* 每排放四遍，移动四分之一正好接上开头。这时还剩三遍，约 4900 像素，比它更宽的窗口才会露出空白。
                读屏软件和 Tab 键只走第二遍，它的两边总有别的话题，所以走到哪个，哪个都不会停在淡出的地方 */}
            {[1, 2, 3, 4].map((round) =>
              topics.map(({ name, ids, fit }) => {
                const isCopy = round !== 2;
                const isAll = ids.length === 0;
                return (
                  <button
                    key={`${round} ${name}`}
                    className="topic label-lg"
                    type="button"
                    aria-pressed={isAll ? !isStill : name === chosen}
                    aria-hidden={isCopy || undefined}
                    tabIndex={isCopy ? -1 : undefined}
                    onMouseDown={isCopy ? keepFocus : undefined}
                    onClick={isAll ? onShowAll : (event) => onChoose(name, event)}
                  >
                    <img src={isAll ? '/images/logo.svg' : findPicture(ids[0])?.src} alt="" style={{ objectFit: fit }} />
                    {name}
                  </button>
                );
              }),
            )}
          </div>
        </div>
      ))}
    </div>
  );
}
