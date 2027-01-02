// 图片详情页：每张图片都有自己的网址，例如 /picture/NW-000029。
// 手机布局、没有这张图片和没有加载出来的样子，都在这一个页面里
import { useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useNavigationType, useParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { PictureWall } from '../components/PictureWall';
import { pictureIdFrom, relatedPictures, usePicture, usePictures } from '../data/pictures';
import { Comments } from '../features/picture/Comments';
import { PictureButtons } from '../features/picture/PictureButtons';
import { PictureInfo } from '../features/picture/PictureInfo';
import { PictureStage } from '../features/picture/PictureStage';

const BAR_HEIGHT = 56; // 手机上顶栏的高度，见 picture.css

/** 优先展示画面相似的图片，电脑上最多 15 张，手机上最多 12 张。 */
function RelatedPictures({ id }: { id: number }) {
  const { pictures, status } = usePictures(relatedPictures(id));
  const [isPhone, setIsPhone] = useState(() => window.matchMedia('(max-width: 767px)').matches);
  useEffect(() => {
    const media = window.matchMedia('(max-width: 767px)');
    const onChange = () => setIsPhone(media.matches);
    media.addEventListener('change', onChange);
    return () => media.removeEventListener('change', onChange);
  }, []);

  const most = isPhone ? 12 : 15;
  if (pictures.length === 0 && status !== 'loading') return null;
  return (
    <div className="picture-related">
      <h2 className="headline-md">相似的奶蛙</h2>
      <PictureWall list={{ pictures: pictures.slice(0, most), status }} label="相似的奶蛙">
        {(picture, image) => (
          <Link className="card" to={picture.href} aria-label={picture.label}>
            {image}
          </Link>
        )}
      </PictureWall>
    </div>
  );
}

/** 每张图片用一个新的（见下面的 key），所以图片有没有载入和正在回复的评论不会带到下一张 */
function OpenPicture({ code }: { code: string }) {
  const id = pictureIdFrom(code);
  const { picture, isMissing, hasFailed, retry } = usePicture(id);
  // 有了网址里的编号，就可以先显示图片，不用等接口回答。没有这张图片时，接口会说
  const isThere = id !== null && !isMissing && !hasFailed;
  const name = picture?.name;
  const title = picture?.title ?? code;
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const imageRef = useRef<HTMLImageElement | null>(null);

  useEffect(() => {
    document.title = `奶蛙档案馆 — ${title}`;
  }, [title]);

  // 点链接来到这里时，把焦点给标题。读屏软件会念出它，按 Tab 也从这里接着走
  const navigationType = useNavigationType();
  useEffect(() => {
    if (navigationType === 'PUSH') headingRef.current?.focus({ preventScroll: true });
  }, []);

  // 每张图只入场一次。重试或关闭“减少动态效果”时，已经看到的内容留在原位。
  const [isOpening, setIsOpening] = useState(navigationType === 'PUSH');
  useLayoutEffect(() => {
    if (!isOpening) return;
    const motion = window.matchMedia('(prefers-reduced-motion: reduce)');
    const stop = () => setIsOpening(false);
    if (!isThere || motion.matches) return stop();
    motion.addEventListener('change', stop);
    return () => motion.removeEventListener('change', stop);
  }, [isOpening, isThere]);

  // 直接打开图片的网址时，前面没有可以返回的页面，就去探索页
  const navigate = useNavigate();
  const { key, state } = useLocation();
  const isFirstPage = key === 'default' || state?.directPicture === true;
  useEffect(() => {
    if (picture && picture.id !== id) {
      navigate(picture.href, { replace: true, state: { ...state, directPicture: isFirstPage } });
    }
  }, [id, picture, navigate, state, isFirstPage]);

  function goBack() {
    if (isFirstPage) navigate('/explore');
    else navigate(-1);
  }

  // 按 Esc 也是返回，一直按着只算一次。在输入框和对话框里按的，由它们自己处理
  useEffect(() => {
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key !== 'Escape' || event.repeat || event.defaultPrevented) return;
      const isInField = event.target instanceof Element && event.target.closest('input, textarea');
      if (!isInField && !document.querySelector('dialog[open]')) goBack();
    }
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [isFirstPage]);

  // 手机上，编号在顶栏里。标题就是编号时，等它滚到顶栏后面，顶栏才显示
  const [isHeadingBehindBar, setIsHeadingBehindBar] = useState(false);
  useEffect(() => {
    if (!headingRef.current) return;
    const observer = new IntersectionObserver(
      ([{ isIntersecting, boundingClientRect }]) => {
        // 图片很高时，标题一开始还在屏幕下面，那时也看不到它
        setIsHeadingBehindBar(!isIntersecting && boundingClientRect.top < BAR_HEIGHT);
      },
      { rootMargin: `-${BAR_HEIGHT}px 0px 0px` },
    );
    observer.observe(headingRef.current);
    return () => observer.disconnect();
  }, [isThere]);

  return (
    <>
      <div className="picture-bar">
        <button className="picture-back" type="button" aria-label="返回" onClick={goBack}>
          <Icon name="chevron-left" />
        </button>
        <span className="picture-bar-code number" aria-hidden={!name} data-shown={!!name || isHeadingBehindBar}>
          {code}
        </span>
      </div>

      {isThere && (
        <div className="picture-top" data-opening={isOpening}>
          <PictureStage id={id} picture={picture} title={title} imageRef={imageRef} />
          <aside className="picture-panel" aria-label="图片信息">
            <PictureInfo code={code} picture={picture} headingRef={headingRef} />
            <PictureButtons id={id} code={code} imageRef={imageRef} />
          </aside>
        </div>
      )}
      {picture && (
        <>
          <Comments key={picture.id} picture={picture} />
          <RelatedPictures id={picture.id} />
        </>
      )}

      {isMissing && (
        <div className="picture-problem notice-enter">
          <h1 className="headline-md">没有找到这张图片</h1>
          <p className="body-md">编号可能写错了，也可能图片已经移走了</p>
          <Link className="button label-lg" to="/explore">
            看看其他奶蛙
          </Link>
        </div>
      )}
      {hasFailed && (
        <div className="picture-problem notice-enter">
          <h1 className="headline-md">图片没有加载出来</h1>
          <button className="button label-lg" type="button" onClick={retry}>
            再试一次
          </button>
        </div>
      )}
    </>
  );
}

export function PicturePage() {
  const { code = '' } = useParams();
  return (
    <AppShell activeNav="explore" pageClassName="page-picture">
      <OpenPicture key={code} code={code} />
    </AppShell>
  );
}
