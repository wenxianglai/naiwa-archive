import type {
  MouseEvent as ReactMouseEvent,
  PointerEvent as ReactPointerEvent,
  SyntheticEvent,
  TouchEvent as ReactTouchEvent,
} from 'react';
import { useEffect, useRef, useState } from 'react';
import { Link, useLocation } from 'react-router-dom';
import { listPictures, relatedPictures, type PictureItem } from '../data/pictures';
import { useVisitor } from '../data/visitor';
import { Icon } from './Icon';

// 示例档案信息，按编号轮流显示。接入 API 后换成接口返回的数据
const FIRST_SEEN = ['2024.06', '2024.09', '2025.01', '2025.04', '2025.08'];
const AUTHORS = ['未知', '奶蛙档案馆', '社区投稿', '匿名画师'];

// 手机上打开系统的分享面板。电脑上把图片放进剪贴板，可以直接粘贴到聊天窗口
function canShareFiles(): boolean {
  if (!window.matchMedia('(pointer: coarse)').matches) return false;
  try {
    return !!navigator.canShare?.({ files: [new File([''], '.png', { type: 'image/png' })] });
  } catch {
    return false;
  }
}

export function openedPictureFromHash(hash: string): PictureItem | undefined {
  if (!hash) return undefined;
  return listPictures().find((picture) => picture.href === hash);
}

/**
 * 直接打开一张图片的网址时，先在历史里垫上没有打开图片的页面，返回时才会留在网站里。
 * 要在 React Router 开始之前调用，因为它一开始就会写 history.state。刷新时 state 里有记录，不用再垫
 */
export function keepBackInSite() {
  const { hash, href, pathname, search } = window.location;
  if (window.history.state || !openedPictureFromHash(hash)) return;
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
  useVisitor();
  const location = useLocation();
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const stepsRef = useRef(0);
  const pressedOutsideRef = useRef(false);
  const pullFromRef = useRef(0);
  const labelTimerRef = useRef<number | undefined>(undefined);
  const focusAfterCloseRef = useRef(() => {});

  const picture = openedPictureFromHash(location.hash);
  const canShare = canShareFiles();
  // 微信和 QQ 里的网页不能下载图片，也没有分享面板，但是可以长按图片
  const isInChat = /MicroMessenger| QQ\//.test(navigator.userAgent);

  const [stepCount, setStepCount] = useState(0);
  // 按下“分享”或“保存原图”以后，按钮上的文字换成结果，过一会儿再换回来
  const [result, setResult] = useState<{ button: 'send' | 'download'; text: string } | null>(null);
  const labelOf = (button: 'send' | 'download', name: string) => (result?.button === button ? result.text : name);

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

    if (!picture) {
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

    setResult(null);

    if (!dialog.open) {
      // 关闭以后，浏览器把焦点还给打开之前的元素。Safari 点链接时不给它焦点，所以先补上
      const link = `main a[href="${picture.href}"]:not([tabindex="-1"])`;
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
  }, [picture?.id, location.hash]);

  useEffect(() => {
    return () => window.clearTimeout(labelTimerRef.current);
  }, []);

  // 关闭按钮、灰色背景和下拉都只关掉面板，到这里再把网址退回打开之前的样子
  function closeModal() {
    focusAfterCloseRef.current();
    if (openedPictureFromHash(window.location.hash)) {
      window.history.go(-Math.max(1, stepsRef.current));
    }
  }

  // 按 Esc，或者在安卓的 Chrome 里用返回手势，和点“返回”一样退一步
  function handleCancel(event: SyntheticEvent<HTMLDialogElement>) {
    if (!event.nativeEvent.cancelable) return; // 有时浏览器不让拦，面板会直接关上，closeModal 会处理网址
    event.preventDefault();
    window.history.back();
  }

  function showResult(button: 'send' | 'download', text: string) {
    setResult({ button, text });
    window.clearTimeout(labelTimerRef.current);
    labelTimerRef.current = window.setTimeout(() => setResult(null), 1600);
  }

  // 剪贴板只收 PNG，很多聊天软件也不认识 WebP
  async function pictureAsPng(): Promise<Blob> {
    const image = imgRef.current;
    if (!image) throw new Error('Image not loaded');
    await image.decode();
    const canvas = document.createElement('canvas');
    canvas.width = image.naturalWidth;
    canvas.height = image.naturalHeight;
    canvas.getContext('2d')?.drawImage(image, 0, 0);
    return new Promise((resolve, reject) => {
      canvas.toBlob((blob) => {
        if (blob) resolve(blob);
        else reject(new Error('PNG conversion failed'));
      });
    });
  }

  async function handleSend() {
    if (!picture) return;
    try {
      if (canShare) {
        await navigator.share({ files: [new File([await pictureAsPng()], `${picture.code}.png`, { type: 'image/png' })] });
        return;
      }
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': pictureAsPng() })]);
      showResult('send', '已复制');
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') return; // 打开了分享面板，又取消了
      showResult('send', '没有成功');
    }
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

  const related = picture ? relatedPictures(picture) : [];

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
      {picture && (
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
            <span className="detail-code title-md number">{picture.code}</span>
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
            {/* 每张图片用一个新的 <img>。只换 src 的话，网速慢时名字已经换了，看到的还是上一张 */}
            <img
              key={picture.id}
              ref={imgRef}
              className="detail-picture"
              src={picture.src}
              alt={picture.title}
              width={picture.width}
              height={picture.height}
              style={{
                // 小图不放大
                maxWidth: `min(${picture.width}px, var(--tallest) * ${picture.width / picture.height})`,
              }}
            />

            <div className="detail-actions label-lg">
              <button
                className="detail-like number"
                type="button"
                aria-label={`点赞，${picture.likes}`}
                aria-pressed={picture.liked}
                onClick={picture.toggleLiked}
              >
                <Icon name={picture.heart} />
                <span>{picture.likes}</span>
              </button>
              <button className="detail-send" type="button" onClick={handleSend}>
                <Icon name="share" />
                <span aria-live="polite">{labelOf('send', canShare ? '分享' : '复制图片')}</span>
              </button>
            </div>

            {/* 图片由浏览器去保存，存好了没有，页面不知道 */}
            <a
              className="detail-download label-lg"
              href={picture.src}
              download={`${picture.code}.webp`}
              onClick={() => showResult('download', '正在保存…')}
            >
              <Icon name="download" />
              <span aria-live="polite">{labelOf('download', '保存原图')}</span>
            </a>
            <p className="detail-hint body-md">长按图片，可以保存或发给朋友</p>

            <div>
              <h2 className="headline-md" id="detail-title">
                {picture.title}
              </h2>
              <Link
                className="detail-tag label-md"
                to={`/categories?${new URLSearchParams({ tag: picture.tag })}`}
              >
                #{picture.tag}
              </Link>
            </div>

            <h3 className="divider label-md">档案信息</h3>
            <dl className="facts body-md">
              <dt>出现时间</dt>
              <dd>{FIRST_SEEN[picture.id % FIRST_SEEN.length]}</dd>
              <dt>收录时间</dt>
              <dd>2026.12.01</dd>
              <dt>作者</dt>
              <dd>{AUTHORS[picture.id % AUTHORS.length]}</dd>
              <dt>所属系列</dt>
              <dd>
                <Link
                  className="detail-series"
                  to={`/categories?${new URLSearchParams({ series: picture.series })}`}
                >
                  {picture.series}
                </Link>
              </dd>
            </dl>

            <h3 className="divider label-md">相关奶蛙</h3>
            <div className="related">
              {related.map((other) => (
                <a key={other.id} href={other.href}>
                  <img src={other.src} alt={other.title} />
                </a>
              ))}
            </div>
          </div>
        </>
      )}
    </dialog>
  );
}
