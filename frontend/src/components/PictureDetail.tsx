// 图片详情里的内容：图片、按钮、标签、系列和相关图片。装着它的面板在 PictureDetailModal.tsx 里
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { api } from '../data/api';
import { relatedPictures, usePictures, type PictureItem } from '../data/pictures';
import { rememberSize, useSizes } from '../data/sizes';
import { Icon } from './Icon';

// 手机上打开系统的分享面板。电脑上把图片放进剪贴板，可以直接粘贴到聊天窗口
function canShareFiles(): boolean {
  if (!window.matchMedia('(pointer: coarse)').matches) return false;
  try {
    return !!navigator.canShare?.({ files: [new File([''], '.png', { type: 'image/png' })] });
  } catch {
    return false;
  }
}

// 剪贴板只收 PNG
async function asPng(image: HTMLImageElement | null): Promise<Blob> {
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

/** 系列或标签相近的三张图片 */
function RelatedPictures({ id }: { id: number }) {
  const { pictures, status } = usePictures(relatedPictures(id));
  if (pictures.length === 0 && status !== 'loading') return null;
  return (
    <>
      <h3 className="divider label-md">相关奶蛙</h3>
      <div className="related">
        {pictures.length === 0 && [1, 2, 3].map((number) => <span key={number} />)}
        {pictures.slice(0, 3).map((other) => (
          <a key={other.id} href={other.href} aria-label={other.label}>
            <img src={api.image(other.id, 320)} alt="" />
          </a>
        ))}
      </div>
    </>
  );
}

/** 每张图片用一个新的（见 PictureDetailModal 里的 key），所以按钮上的“已复制”不会带到下一张 */
export function PictureDetail({ picture }: { picture: PictureItem }) {
  const { id, code, tags, series } = picture;
  const imageRef = useRef<HTMLImageElement | null>(null);
  const [isLoaded, setIsLoaded] = useState(false);

  const canShare = canShareFiles();
  // 按下“分享”或“保存原图”以后，按钮上的文字换成结果，过一会儿再换回来
  const [result, setResult] = useState<{ button: 'send' | 'download'; text: string } | null>(null);
  const labelOf = (button: 'send' | 'download', name: string) => (result?.button === button ? result.text : name);
  useEffect(() => {
    const timer = window.setTimeout(() => setResult(null), 1600);
    return () => window.clearTimeout(timer);
  }, [result]);

  async function handleSend() {
    try {
      if (canShare) {
        const file = new File([await asPng(imageRef.current)], `${code}.png`, { type: 'image/png' });
        await navigator.share({ files: [file] });
        return;
      }
      await navigator.clipboard.write([new ClipboardItem({ 'image/png': asPng(imageRef.current) })]);
      setResult({ button: 'send', text: '已复制' });
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') return; // 打开了分享面板，又取消了
      setResult({ button: 'send', text: '没有成功' });
    }
  }

  // 图片载入以前就按大小留好位置，还不知道大小时先留正方形
  const size = useSizes().get(id);
  const ratio = size ? size.width / size.height : 1;
  // 小图不放大。最长的一边正好是 640 时，见过的可能只是预览图，原图也许更大
  const isExact = size && Math.max(size.width, size.height) !== 640;

  return (
    <>
      <img
        ref={imageRef}
        className="detail-picture"
        src={api.image(id, 'original')}
        alt={code}
        onLoad={(event) => {
          rememberSize(id, event.currentTarget);
          setIsLoaded(true);
        }}
        style={{
          maxWidth: `min(${isExact ? `${size.width}px` : '100%'}, var(--tallest) * ${ratio})`,
          aspectRatio: `auto ${ratio}`,
          // 原图来到以前，先看预览图
          backgroundImage: isLoaded ? undefined : `url("${api.image(id, 640)}")`,
        }}
      />

      <div className="detail-actions label-lg">
        <button
          className="detail-like number"
          type="button"
          aria-label={`点赞，${picture.likeNote ?? picture.likes}`}
          aria-pressed={picture.liked}
          onClick={picture.toggleLiked}
        >
          <Icon name={picture.heart} />
          <span>{picture.likeNote ?? picture.likes}</span>
        </button>
        <button className="detail-send" type="button" onClick={handleSend}>
          <Icon name="share" />
          <span aria-live="polite">{labelOf('send', canShare ? '分享' : '复制图片')}</span>
        </button>
      </div>

      {/* 图片由浏览器去保存，存好了没有，页面不知道。文件名由后端决定 */}
      <a
        className="detail-download label-lg"
        href={api.image(id, 'original', true)}
        download
        onClick={() => setResult({ button: 'download', text: '正在保存…' })}
      >
        <Icon name="download" />
        <span aria-live="polite">{labelOf('download', '保存原图')}</span>
      </a>
      <p className="detail-hint body-md">长按图片，可以保存或发给朋友</p>

      {tags.length > 0 && (
        <div className="detail-tags">
          {tags.map((tag) => (
            <Link key={tag} className="detail-tag label-md" to={`/categories?${new URLSearchParams({ tag })}`}>
              #{tag}
            </Link>
          ))}
        </div>
      )}
      {series && (
        <dl className="facts body-md">
          <dt>所属系列</dt>
          <dd>
            <Link className="detail-series" to={`/categories?${new URLSearchParams({ series })}`}>
              {series}
            </Link>
          </dd>
        </dl>
      )}

      <RelatedPictures id={id} />
    </>
  );
}
