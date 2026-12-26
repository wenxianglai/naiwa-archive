import type {
  MouseEvent as ReactMouseEvent,
  PointerEvent as ReactPointerEvent,
  SyntheticEvent,
  TouchEvent as ReactTouchEvent,
} from 'react';
import { useEffect, useRef, useState } from 'react';
import { useLocation } from 'react-router-dom';
import { codeOf, pictureIdFrom, usePicture } from '../data/pictures';
import { Icon } from './Icon';
import { PictureDetail } from './PictureDetail';

/**
 * 直接打开一张图片的网址时，先在历史里垫上没有打开图片的页面，返回时才会留在网站里。
 * 要在 React Router 开始之前调用，因为它一开始就会写 history.state。刷新时 state 里有记录，不用再垫
 */
export function keepBackInSite() {
  const { hash, href, pathname, search } = window.location;
  if (window.history.state || pictureIdFrom(hash) === null) return;
  window.history.replaceState(null, '', pathname + search);
  window.history.pushState(null, '', href);
}

/**
 * 关闭图片以后，浏览器把焦点还给打开它的链接。但是在“我的”里取消点赞，那个链接就从列表里消失了，
 * 这时把焦点放在补上来的那一张。打开时调用，记下位置，关闭时调用它返回的函数
 */
function rememberOpener() {
  const links = () => [...document.querySelectorAll<HTMLElement>('main a:not([tabindex="-1"])')];
  const page = () => window.location.pathname + window.location.search;

  const opener = document.activeElement;
  const position = links().findIndex((link) => link === opener);
  const openedOn = page();

  return () => {
    // 点了面板里的话题时，页面已经换了，不用管
    if (position < 0 || opener?.isConnected || page() !== openedOn) return;
    const linksNow = links();
    (linksNow[position] ?? linksNow.at(-1))?.focus({ preventScroll: true });
  };
}

/**
 * 图片详情，所有页面共用。打开哪一张由网址决定，页面只要写普通的链接：
 *   <a href="#NW-000029">  →  打开 29 号
 * 所以返回会关掉图片，# 前面的搜索和分类也都留着
 */
export function PictureDetailModal() {
  const location = useLocation();
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const stepsRef = useRef(0);
  const pressedOutsideRef = useRef(false);
  const pullFromRef = useRef(0);
  const focusAfterCloseRef = useRef(() => {});

  const id = pictureIdFrom(location.hash);
  const { picture, isMissing, hasFailed, retry } = usePicture(id);
  // 微信和 QQ 里的网页不能下载图片，也没有分享面板，但是可以长按图片
  const isInChat = /MicroMessenger| QQ\//.test(navigator.userAgent);

  const [stepCount, setStepCount] = useState(0);

  // 连点两下时，第一下可能让别的按钮出现在手指下面。半秒以内的第二下落在新出现的按钮上，就不算
  useEffect(() => {
    let lastClick: { time: number; x: number; y: number; control: Element | null } = {
      time: -Infinity,
      x: 0,
      y: 0,
      control: null,
    };
    const controlOf = (element: EventTarget | null): Element | null =>
      element instanceof Element ? (element.closest('a, button') ?? element) : null;

    const onDocumentClick = (event: MouseEvent) => {
      const { time, x, y, control } = lastClick;
      // 用键盘按的不算连点，那时 event.detail 是 0
      const isSecond =
        event.detail > 0 &&
        event.timeStamp - time < 500 &&
        Math.hypot(event.clientX - x, event.clientY - y) < 40;
      // 上次点的地方，现在是什么
      const controlNow = controlOf(document.elementFromPoint(x, y));
      // 点了一张图片，马上又点旁边那张，也不算连点
      const isNeighbour =
        control?.matches('.card') && event.target instanceof Element && !!event.target.closest('.card');

      if (isSecond && !isNeighbour && controlNow !== control) {
        event.preventDefault();
        event.stopPropagation();
        return;
      }
      lastClick = { time: event.timeStamp, x: event.clientX, y: event.clientY, control: controlOf(event.target) };
    };

    // true 表示先于按钮自己的点击执行
    document.addEventListener('click', onDocumentClick, true);
    return () => document.removeEventListener('click', onDocumentClick, true);
  }, []);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (id === null) {
      stepsRef.current = 0;
      setStepCount(0);
      if (dialog.open) dialog.close();
      return;
    }

    // 从页面走到现在这张图片，经过了几个链接。记在浏览器的历史里，前进、后退回到它时就读那个数
    const steps: number = window.history.state?.detailSteps ?? stepsRef.current + 1;
    stepsRef.current = steps;
    setStepCount(steps);
    window.history.replaceState({ ...window.history.state, detailSteps: steps }, '');

    if (!dialog.open) {
      // 关闭以后，浏览器把焦点还给打开之前的元素。Safari 点链接时不给它焦点，所以先补上
      const link = `main a[href="#${codeOf(id)}"]:not([tabindex="-1"])`;
      if (!document.activeElement?.matches(link)) {
        document.querySelector<HTMLElement>(link)?.focus({ preventScroll: true });
      }
      focusAfterCloseRef.current = rememberOpener();
      dialog.style.transform = ''; // 上次如果是往下拉关上的，面板还停在屏幕外面
      dialog.showModal();
    }
    dialog.scrollTop = 0;
    // 焦点放在面板上：读屏软件会念出图片的名字，按 Tab 接着到第一个按钮
    dialog.focus();
  }, [id]);

  // 关闭按钮、灰色背景和下拉都只关掉面板，到这里再把网址退回打开之前的样子
  function closeModal() {
    focusAfterCloseRef.current();
    if (pictureIdFrom(window.location.hash) !== null) window.history.go(-Math.max(1, stepsRef.current));
  }

  // 按 Esc，或者在安卓的 Chrome 里用返回手势，和点“返回”一样退一步
  function handleCancel(event: SyntheticEvent<HTMLDialogElement>) {
    if (!event.nativeEvent.cancelable) return; // 有时浏览器不让拦，面板会直接关上，closeModal 会处理网址
    event.preventDefault();
    window.history.back();
  }

  // 点面板外面的灰色背景也能关闭。从面板里按住、拖到外面才松开的不算，例如选文字的时候
  function handlePointerDown(event: ReactPointerEvent<HTMLDialogElement>) {
    pressedOutsideRef.current = event.target === dialogRef.current;
  }

  function handleDialogClick(event: ReactMouseEvent<HTMLDialogElement>) {
    if (pressedOutsideRef.current && event.target === dialogRef.current) {
      dialogRef.current?.close();
    }
  }

  // 往下拉了多远。宽屏上的面板在屏幕中间，不能拉
  function pulledDistance(event: ReactTouchEvent<HTMLDivElement>): number {
    if (!window.matchMedia('(max-width: 767px)').matches) return 0;
    const touch = event.changedTouches[0];
    return touch ? Math.max(0, touch.clientY - pullFromRef.current) : 0;
  }

  function handlePullStart(event: ReactTouchEvent<HTMLDivElement>) {
    const touch = event.changedTouches[0];
    if (touch) pullFromRef.current = touch.clientY;
  }

  function handlePullMove(event: ReactTouchEvent<HTMLDivElement>) {
    const dialog = dialogRef.current;
    if (!dialog) return;
    dialog.style.transition = 'none'; // 紧跟着手指
    dialog.style.transform = `translateY(${pulledDistance(event)}px)`;
  }

  // 拉过 90px 就滑出屏幕，不到就弹回去
  function handlePullEnd(event: ReactTouchEvent<HTMLDivElement>) {
    const dialog = dialogRef.current;
    if (!dialog) return;
    const far = event.type === 'touchend' && pulledDistance(event) > 90;
    dialog.style.transition = '';
    dialog.style.transform = far ? 'translateY(100%)' : '';
    if (far) window.setTimeout(() => dialog.close(), 220); // 比 detail.css 里的 240ms 短一点，关上时刚好滑出去
  }

  return (
    <dialog
      ref={dialogRef}
      className={`detail${isInChat ? ' detail-in-chat' : ''}`}
      tabIndex={-1}
      aria-labelledby="detail-title"
      onClose={closeModal}
      onCancel={handleCancel}
      onPointerDown={handlePointerDown}
      onClick={handleDialogClick}
    >
      {id !== null && (
        <>
          <div
            className="detail-top"
            onTouchStart={handlePullStart}
            onTouchMove={handlePullMove}
            onTouchEnd={handlePullEnd}
            onTouchCancel={handlePullEnd}
          >
            <span className="detail-grip" aria-hidden="true" />
            <button
              className="detail-back"
              type="button"
              aria-label="返回"
              hidden={stepCount < 2}
              onClick={() => window.history.back()}
            >
              <Icon name="chevron-left" />
            </button>
            <h2 className="detail-code title-md number" id="detail-title">
              {codeOf(id)}
            </h2>
            <button
              className="detail-close"
              type="button"
              aria-label="关闭"
              onClick={() => dialogRef.current?.close()}
            >
              <Icon name="close" />
            </button>
          </div>

          <div className="detail-body">
            {picture && <PictureDetail key={id} picture={picture} />}

            {isMissing && (
              <div className="detail-note">
                <h3 className="title-md">没有找到这张图片</h3>
                <p className="body-md">编号可能写错了，也可能图片已经移走了</p>
                <button className="button label-lg" type="button" onClick={() => dialogRef.current?.close()}>
                  看看其他奶蛙
                </button>
              </div>
            )}

            {hasFailed && (
              <div className="detail-note">
                <h3 className="title-md">图片没有加载出来</h3>
                <button className="button label-lg" type="button" onClick={retry}>
                  再试一次
                </button>
              </div>
            )}
          </div>
        </>
      )}
    </dialog>
  );
}
