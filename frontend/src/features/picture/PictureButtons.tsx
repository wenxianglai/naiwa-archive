// 图片详情里的按钮：复制图片（手机上是分享）和保存原图。在微信和 QQ 里换成一句提示
import { useEffect, useState, type RefObject } from 'react';
import { Icon } from '../../components/Icon';
import { api } from '../../data/api';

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
  if (image.complete && image.naturalWidth === 0) image.src = image.src; // 刚才没有载入，就再取一次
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

interface PictureButtonsProps {
  readonly id: number;
  readonly code: string;
  /** 页面上的那张原图，复制和分享的就是它 */
  readonly imageRef: RefObject<HTMLImageElement | null>;
}

export function PictureButtons({ id, code, imageRef }: PictureButtonsProps) {
  const canShare = canShareFiles();
  const [isSending, setIsSending] = useState(false);

  // 按下“分享”或“保存原图”以后，按钮上的文字换成结果，过一会儿再换回来
  const [result, setResult] = useState<{ button: 'send' | 'download'; text: string } | null>(null);
  const labelOf = (button: 'send' | 'download', name: string) =>
    result?.button === button ? <span key={result.text} className="notice-text">{result.text}</span> : name;
  useEffect(() => {
    const timer = window.setTimeout(() => setResult(null), 1600);
    return () => window.clearTimeout(timer);
  }, [result]);

  async function handleSend() {
    if (isSending) return;
    setIsSending(true);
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
    } finally {
      setIsSending(false);
    }
  }

  // 微信和 QQ 里的网页不能下载图片，也没有分享面板，但是可以长按图片
  if (/MicroMessenger| QQ\//.test(navigator.userAgent)) {
    return <p className="picture-buttons picture-hint body-md">长按图片，可以保存或发给朋友</p>;
  }

  return (
    <div className="picture-buttons label-lg">
      <button
        className="picture-send"
        type="button"
        aria-busy={isSending}
        aria-disabled={isSending}
        onClick={handleSend}
      >
        <Icon name="share" />
        <span aria-live="polite">{labelOf('send', canShare ? '分享' : '复制图片')}</span>
      </button>
      {/* 图片由浏览器去保存，存好了没有，页面不知道。文件名由后端决定 */}
      <a
        className="picture-download"
        href={api.image(id, 'original', true)}
        download
        onClick={() => setResult({ button: 'download', text: '正在保存…' })}
      >
        <Icon name="download" />
        <span aria-live="polite">{labelOf('download', '保存原图')}</span>
      </a>
    </div>
  );
}
