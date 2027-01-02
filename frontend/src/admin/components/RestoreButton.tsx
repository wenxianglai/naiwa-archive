import { useRef, useState } from 'react';
import type { Entry, Picture, RestoreIssue } from '../data/api';
import { api, imageOf, restoredImageOf, waitingImageOf } from '../data/api';
import { restoreAction, restoreReason, sizeOf } from '../format';
import { Dialog, DialogHeader } from './Dialog';
import { PressButton } from './PressButton';
import { ReadyImage } from './ReadyImage';

interface RestoreProps {
  readonly source: Entry | Picture;
  readonly buttonClassName?: string;
  readonly canPress?: () => boolean;
  readonly onChecked?: (digest: string, issues: readonly RestoreIssue[], restored: string | null) => void;
  readonly onApply: (restored: string) => Promise<void>;
}

interface Preview {
  readonly residual: boolean;
  readonly unchanged: boolean;
  readonly restored: string;
  readonly canPress?: () => boolean;
  readonly issues: readonly RestoreIssue[];
  readonly images: readonly HTMLImageElement[];
}

async function load(src: string, alt: string) {
  const image = new Image();
  image.src = src;
  image.alt = alt;
  await image.decode().catch(() => {
    throw new Error('无法打开对比图，请重新修复');
  });
  return image;
}

export function RestoreButton({ source, buttonClassName = "plain-button", onChecked, onApply, canPress }: RestoreProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const [preview, setPreview] = useState<'checking' | 'clear' | Preview | null>(null);
  const { digest } = source;

  async function check() {
    setPreview('checking');
    try {
      const { issues, restored, residual_watermark, unchanged } = await api.restore(source);
      onChecked?.(digest, issues, restored);
      if (!ref.current?.open) return;
      if (!restored) {
        setPreview('clear');
        return;
      }
      const original = 'id' in source ? imageOf(source.id, 'original', digest) : waitingImageOf(digest);
      const images = await Promise.all([
        load(original, '原图'),
        load(restoredImageOf(digest, restored), '修复后'),
      ]);
      if (ref.current?.open) {
        setPreview({ restored, issues, images, canPress, residual: residual_watermark === true, unchanged: unchanged === true });
      }
    } catch (error) {
      if (!ref.current?.open) return;
      ref.current.close();
      throw error;
    }
  }

  return (
    <>
      <PressButton className={buttonClassName} canPress={canPress} onPress={check} aria-haspopup="dialog">
        去水印高清
      </PressButton>
      {preview && (
        <Dialog
          ref={ref}
          className="dialog dialog-restore"
          aria-labelledby="restore-title"
          onClosed={() => setPreview(null)}
          onKeyDown={(event) => {
            event.stopPropagation();
            if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 's') event.preventDefault();
          }}
        >
          <DialogHeader icon="pictures" id="restore-title">去水印高清</DialogHeader>
          <div className="dialog-body">
            {typeof preview === 'string' ? (
              <p role="status">
                {preview === 'checking' ? (
                  <span className="loading-label">
                    <span className="loading-mark" aria-hidden="true" />
                    正在检测和修复…
                  </span>
                ) : (
                  <span className="notice-text">没有发现水印或清晰度问题，已保留原图。</span>
                )}
              </p>
            ) : (
              <>
                <p className="notice-enter" role="status">
                  <b>{preview.unchanged ? '已检出，图像未改变' : restoreAction(preview.issues)}</b> · 原图疑似{restoreReason(preview.issues)}。
                  {preview.residual ? '修复图仍疑似有水印，请放大核对。' : '请核对修复图的水印、配字和细节。'}
                </p>
                <div className="restore-images">
                  {preview.images.map((image) => (
                    <figure key={image.alt}>
                      <ReadyImage image={image} href={image.src} aria-label={`放大查看${image.alt}`} title="放大查看" />
                      <figcaption>{image.alt} <span className="muted">{sizeOf(image)}</span></figcaption>
                    </figure>
                  ))}
                </div>
                <div className="button-pair">
                  <button type="button" className="button button-quiet" data-close>保留原图</button>
                  <PressButton className="button" disabled={preview.unchanged}
                    canPress={preview.canPress} onPress={() => onApply(preview.restored)}>
                    {'id' in source ? '替换为修复图' : '通过修复图'}
                  </PressButton>
                </div>
              </>
            )}
          </div>
        </Dialog>
      )}
    </>
  );
}
