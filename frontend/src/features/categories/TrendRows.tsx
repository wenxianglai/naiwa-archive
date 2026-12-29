import type { CSSProperties, FocusEvent, MouseEvent, TouchEvent, WheelEvent } from 'react';
import { useEffect, useRef, useState } from 'react';
import { api } from '../../data/api';
import type { Category } from '../../data/categories';

const MAX_RETRIES = 2;

function retryDelay(attempt: number): number {
  return attempt === 0 ? 350 + Math.random() * 250 : 1000 + Math.random() * 400;
}

function TopicCover({ src, lazy }: { src?: string; lazy?: boolean }) {
  const [attempt, setAttempt] = useState(0);
  const [retrying, setRetrying] = useState(false);
  const [failed, setFailed] = useState(false);
  const timerRef = useRef<number | undefined>(undefined);

  useEffect(() => {
    window.clearTimeout(timerRef.current);
    timerRef.current = undefined;
    setAttempt(0);
    setRetrying(false);
    setFailed(false);
    return () => {
      window.clearTimeout(timerRef.current);
      timerRef.current = undefined;
    };
  }, [src]);

  if (!src || failed || retrying) {
    return <span className="topic-cover" aria-hidden="true" />;
  }

  return (
    <img
      key={attempt}
      src={src}
      alt=""
      loading={lazy ? 'lazy' : undefined}
      decoding="async"
      onError={() => {
        if (attempt < MAX_RETRIES) {
          setRetrying(true);
          timerRef.current = window.setTimeout(() => {
            setAttempt((prev) => prev + 1);
            setRetrying(false);
          }, retryDelay(attempt));
        } else {
          setFailed(true);
        }
      }}
    />
  );
}

/** 让一排话题停在现在的位置，从此由访客自己滑 */
function stopRow(row: HTMLElement) {
  const track = row.firstElementChild;
  if (!(track instanceof HTMLElement) || track.style.animationName === 'none') return;
  const transform = getComputedStyle(track).transform;
  if (transform === 'none') return;
  const moved = new DOMMatrixReadOnly(transform).m41;
  track.style.animationName = 'none';
  row.scrollLeft -= moved;
}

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

const ALL: Category = { name: '全部图片', count: 0, covers: [] };

/**
 * 每排放几遍一样的话题。移动一遍的宽度，正好接上开头，这时后面还剩三遍以上，窗口再宽也不会露出空白。
 * 话题少的时候多放几遍，因为一遍很窄。少到一排就放得下时，不移动，只放一遍
 */
function countRounds(topics: number): number {
  return Math.max(4, Math.ceil(27 / topics) + 1);
}
const FEW = 8;

interface TrendRowsProps {
  readonly topics: readonly Category[];
  /** 选中的话题。空的表示没有选话题 */
  readonly chosen: string;
  /** 页面只显示一部分图片时，两排都停下来 */
  readonly isStill: boolean;
  readonly onChoose: (topic: string, event: MouseEvent) => void;
  /** 点了“全部图片” */
  readonly onShowAll: () => void;
}

/** 趋势：两排自己移动的话题 */
export function TrendRows({ topics, chosen, isStill, onChoose, onShowAll }: TrendRowsProps) {
  // 按住时先暂停，只有横滑才交给手指。竖着翻页、轻点或缩放后仍可接着播放。
  const start = useRef<{ clientX: number; clientY: number } | null>(null);
  function hold(event: TouchEvent<HTMLDivElement>) {
    event.currentTarget.dataset.touch = '';
    start.current = event.touches.length === 1 ? event.touches[0] : null;
  }
  function move(event: TouchEvent<HTMLDivElement>) {
    if (!start.current || event.touches.length !== 1) return;
    const x = Math.abs(event.touches[0].clientX - start.current.clientX);
    const y = Math.abs(event.touches[0].clientY - start.current.clientY);
    if (Math.max(x, y) < 5) return;
    start.current = null;
    if (x > y) stopRow(event.currentTarget);
  }
  function release(event: TouchEvent<HTMLDivElement>) {
    if (!event.targetTouches.length) delete event.currentTarget.dataset.touch;
    start.current = null;
  }

  const all = [ALL, ...topics];
  const isFew = all.length < FEW;
  // 图片多的话题排在前面，两排轮流放，所以两排都是从多到少
  const rows = isFew ? [all] : [0, 1].map((row) => all.filter((_, index) => index % 2 === row));

  return (
    <div className="trends" data-still={isStill} data-few={isFew}>
      {rows.map((row) => {
        const rounds = isFew ? 1 : countRounds(row.length);
        return (
          <div
            key={row[0].name}
            className="trend-row"
            onTouchStart={hold}
            onTouchMove={move}
            onTouchEnd={release}
            onTouchCancel={release}
            onWheel={stopOnSidewaysWheel}
            onFocus={stopOnKeyboardFocus}
          >
            <div className="trend-track" style={{ '--rounds': rounds, '--topics': row.length } as CSSProperties}>
              {/* 读屏软件和 Tab 键只走第二遍，它的两边总有别的话题，所以走到哪个，哪个都不会停在淡出的地方 */}
              {Array.from({ length: rounds }, (_, round) =>
                row.map((topic) => {
                  const { name, covers } = topic;
                  const isCopy = rounds > 1 && round !== 1;
                  const isAll = topic === ALL;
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
                      {isAll ? (
                        <img src="/images/logo.svg" alt="" />
                      ) : (
                        // 封面还没有取到或加载失败时，放一个空的圆圈，避免显示裂图图标
                        <TopicCover src={covers.length > 0 ? api.image(covers[0], 320) : undefined} lazy={isCopy} />
                      )}
                      {name}
                    </button>
                  );
                }),
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
