import type { CSSProperties, MouseEvent as ReactMouseEvent, PointerEvent as ReactPointerEvent, ReactNode } from 'react';
import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import type { PictureItem } from '../data/pictures';
import { revealInPage } from '../scrollMotion';
import { Icon } from './Icon';

// 点中或悬停的图片和起点位置。x 和 y 是图片宽和高的百分比，tint 是按钮后面的底色
interface PickedCard {
  readonly id: number;
  readonly x: number;
  readonly y: number;
  readonly tint: string;
  readonly fromHover?: boolean;
}

/** 图片的平均颜色，暗一些，例如 '71, 69, 63' */
function tintOf(image: HTMLImageElement | null | undefined): string {
  const canvas = document.createElement('canvas');
  canvas.width = 1;
  canvas.height = 1;
  const context = canvas.getContext('2d');
  if (!image?.naturalWidth || !context) return '60, 60, 60'; // 图片还没有载入
  context.imageSmoothingQuality = 'high';
  context.drawImage(image, 0, 0, 1, 1);
  const [red, green, blue] = context.getImageData(0, 0, 1, 1).data;
  return [red, green, blue].map((value) => Math.round(value * 0.4)).join(', ');
}

export interface PictureOverlay {
  readonly picked: PickedCard | null;
  readonly actionsRef: React.RefObject<HTMLDivElement | null>;
  readonly handleHoverEnter: (id: number, event: ReactPointerEvent<HTMLDivElement>) => void;
  readonly handleHoverLeave: (id: number, event: ReactPointerEvent<HTMLDivElement>) => void;
  readonly handlePick: (id: number, event: ReactMouseEvent<HTMLButtonElement>) => void;
}

export function usePictureOverlay(resetKey?: string): PictureOverlay {
  const lastCardRef = useRef<HTMLButtonElement | null>(null);
  const actionsRef = useRef<HTMLDivElement>(null);
  const [picked, setPicked] = useState<PickedCard | null>(null);
  const pickedRef = useRef(picked);
  pickedRef.current = picked;

  useEffect(() => {
    setPicked(null);
  }, [resetKey]);

  // 收起图片上的按钮，焦点回到点过的图片
  const putAway = useCallback(() => {
    lastCardRef.current?.focus({ preventScroll: true });
    setPicked(null);
  }, []);

  useEffect(() => {
    const onOutsideClick = (event: MouseEvent) => {
      if (event.target instanceof Element && !event.target.closest('article, dialog')) {
        setPicked(null);
      }
    };
    const onKeyDown = (event: KeyboardEvent) => {
      if (
        event.key === 'Escape' &&
        pickedRef.current &&
        !(event.target instanceof Element && event.target.closest('dialog'))
      ) {
        event.preventDefault();
        putAway();
      }
    };
    window.addEventListener('click', onOutsideClick);
    window.addEventListener('keydown', onKeyDown, { capture: true });
    return () => {
      window.removeEventListener('click', onOutsideClick);
      window.removeEventListener('keydown', onKeyDown, { capture: true });
    };
  }, [putAway]);

  useLayoutEffect(() => {
    const actions = actionsRef.current;
    if (!picked || picked.fromHover || !actions) return;
    // 按两下回车就能打开图片。底部导航挡住按钮时才移动页面。
    actions.querySelector<HTMLElement>('.action-open')?.focus({ preventScroll: true });
    return revealInPage(actions);
  }, [picked]);

  const handlers = useMemo(() => {
    function openOverlay(id: number, tile: Element | null, clientX: number, clientY: number, fromHover: boolean, center = false) {
      const rect = tile?.getBoundingClientRect();
      const x = center || !rect ? 50 : ((clientX - rect.left) / rect.width) * 100;
      const y = center || !rect ? 50 : ((clientY - rect.top) / rect.height) * 100;
      setPicked({ id, x, y, tint: tintOf(tile?.querySelector('img')), fromHover });
    }

    function handleHoverEnter(id: number, event: ReactPointerEvent<HTMLDivElement>) {
      if (event.pointerType !== 'mouse' || pickedRef.current?.id === id) return;
      openOverlay(id, event.currentTarget, event.clientX, event.clientY, true);
    }

    function handleHoverLeave(id: number, event: ReactPointerEvent<HTMLDivElement>) {
      if (event.pointerType !== 'mouse') return;
      setPicked((prev) => (prev?.id === id && prev.fromHover ? null : prev));
    }

    // 点一张图片，在它上面盖一层按钮。颜色从点中的地方散开，用键盘时从正中散开
    function handlePick(id: number, event: ReactMouseEvent<HTMLButtonElement>) {
      // 再次点同一张图片只收起按钮，只有点“详细”才去图片的页面
      if (id === pickedRef.current?.id && !pickedRef.current.fromHover) {
        putAway();
        return;
      }

      lastCardRef.current = event.currentTarget;
      const byKeyboard = event.detail === 0;
      // 按下时图片会缩小一点，所以量它外面的格子
      openOverlay(id, event.currentTarget.parentElement, event.clientX, event.clientY, false, byKeyboard);
    }

    return { actionsRef, handleHoverEnter, handleHoverLeave, handlePick };
  }, [putAway]);

  return useMemo(() => ({ picked, ...handlers }), [picked, handlers]);
}

interface PictureTileProps {
  readonly picture: PictureItem;
  readonly overlay: PictureOverlay;
  readonly children: ReactNode;
}

export function PictureTile({ picture, overlay, children }: PictureTileProps) {
  const [shown, setShown] = useState<PickedCard | null>(null);
  const isOpen = picture.id === overlay.picked?.id;
  const current = isOpen ? overlay.picked : shown;

  useEffect(() => {
    if (isOpen && overlay.picked) {
      setShown(overlay.picked);
      return;
    }
    if (!shown) return;
    const delay = window.matchMedia('(prefers-reduced-motion: reduce)').matches ? 0 : 240;
    const timer = window.setTimeout(() => setShown(null), delay);
    return () => window.clearTimeout(timer);
  }, [isOpen, overlay.picked, shown]);

  return (
    <div
      className="tile"
      onPointerEnter={(event) => overlay.handleHoverEnter(picture.id, event)}
      onPointerLeave={(event) => overlay.handleHoverLeave(picture.id, event)}
    >
      <button
        className="card"
        type="button"
        data-code={picture.code}
        aria-label={picture.label}
        onClick={(event) => overlay.handlePick(picture.id, event)}
      >
        {children}
      </button>

      {current && (
        <div
          className="actions"
          ref={isOpen ? overlay.actionsRef : undefined}
          data-open={isOpen}
          aria-hidden={!isOpen || undefined}
          role="group"
          aria-label="图片操作"
          style={{ '--x': `${current.x}%`, '--y': `${current.y}%`, '--tint': current.tint } as CSSProperties}
        >
          <button
            className="action action-like label-md number"
            type="button"
            tabIndex={isOpen ? undefined : -1}
            aria-label={`点赞，${picture.likeNote ?? picture.likes}`}
            aria-pressed={picture.liked}
            onClick={picture.toggleLiked}
          >
            <Icon name={picture.heart} />
            {picture.likeNote ? <span className="notice-text">{picture.likeNote}</span> : picture.likes}
          </button>
          <Link
            className="action action-open label-md"
            to={picture.href}
            tabIndex={isOpen ? undefined : -1}
          >
            <Icon name="info" />
            详细
          </Link>
        </div>
      )}
    </div>
  );
}
