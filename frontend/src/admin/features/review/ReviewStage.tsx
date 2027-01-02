import type { ComponentProps, CSSProperties, ReactNode } from 'react';
import { ReadyImage } from '../../components/ReadyImage';
import { restoredImageOf, waitingImageOf, type Entry } from '../../data/api';
import { sizeOf, weightOf } from '../../format';
import type { StageImages } from './desk';
import { doubtAbout } from './opinion';

function StagePicture({ image, ...props }: ComponentProps<typeof ReadyImage>) {
  const aspect = image.naturalHeight ? image.naturalWidth / image.naturalHeight : 1;
  return (
    <div className="stage-image" style={{ '--image-aspect': aspect } as CSSProperties}>
      <ReadyImage image={image} {...props} />
    </div>
  );
}

const checkMark = 'M4.5 8.2 7 10.6l4.7-5.1';
const duplicateMark = 'M6.5 6.5h5v5h-5z M4 9V4h5';
const verdictMarks = {
  yes: checkMark,
  no: 'M8 4.2v4.4 M8 11.5v.1',
  unsure: 'M5.8 6a2.2 2.2 0 1 1 3.4 1.8C8.4 8.3 8 8.5 8 9.3 M8 11.8v.1',
  similar: duplicateMark,
  twin: duplicateMark,
};

const verdictColumns = 26;
const verdictRows = 6;
const verdictPixelGrid = { '--pixel-columns': verdictColumns, '--pixel-rows': verdictRows } as CSSProperties;
const verdictPixels = Array.from({ length: verdictColumns * verdictRows }, (_, index) => {
  const column = index % verdictColumns;
  const row = Math.floor(index / verdictColumns);
  const stagger = ((column * 5 + row * 7 + column * row * 3) % 11) * 15;
  // 扫过右边缘后，保留几颗分散的像素，再逐渐清空。
  const tailColumn = column - (verdictColumns - 6);
  const tail = tailColumn >= 0 && (column + row * 2) % 5 === 0 ? 220 + tailColumn * 20 + row * 11 : 0;
  return { '--pixel-delay': `${column * 19 + stagger + tail}ms` } as CSSProperties;
});

export function ReviewStage({ entry, images, restoreControl }: { entry: Entry; images: StageImages; restoreControl: ReactNode }) {
  const restoredPair =
    entry.state === 'waiting' && entry.restored && images.restored
      ? { digest: entry.restored, image: images.restored }
      : null;
  const doubt = doubtAbout(entry);
  const verdictKind = entry.similar ? 'similar' : entry.twin ? 'twin' : entry.suggestion ? undefined : entry.model?.answer;
  const verdict = doubt?.text ?? (verdictKind === 'yes' ? '模型觉得是奶蛙' : '');
  const originalFigure = (
    <figure id="picture">
      <StagePicture
        image={images.original}
        href={waitingImageOf(entry.digest)}
        aria-label={restoredPair ? '放大查看原图' : '看原图'}
        title={restoredPair ? '放大查看' : '看原图'}
      />
      <div className="stage-picture-header">
        {restoredPair ? <b className="stage-corner-label">原图</b> : null}
        {verdict && verdictKind && (
          <span className="button button-small verdict" key={`${entry.digest}:${entry.state}:${verdict}`} title={verdict}
            data-verdict={verdictKind}>
            <svg className="verdict-mark" viewBox="0 0 16 16" aria-hidden="true">
              <path d={verdictMarks[verdictKind]} />
            </svg>
            <span className="verdict-text">{verdict}</span>
            <span className="verdict-pixels" style={verdictPixelGrid} aria-hidden="true">
              {verdictPixels.map((style, index) => <span key={index} style={style} />)}
            </span>
          </span>
        )}
        {restoreControl}
      </div>
      <div className="picture-meta number" title={entry.name}>
        <span id="fact-size">{sizeOf(images.original)}</span>
        <span id="fact-bytes">{weightOf(entry.bytes)}</span>
        <span id="fact-name">{entry.name}</span>
      </div>
    </figure>
  );
  const restoredFigure = restoredPair && (
    <figure id="restored">
      <StagePicture
        image={restoredPair.image}
        href={restoredImageOf(entry.digest, restoredPair.digest)}
        aria-label="放大查看修复后"
        title="放大查看"
      />
      <div className="stage-picture-header">
        <b className="stage-corner-label">修复</b>
      </div>
      <div className="picture-meta number">{sizeOf(restoredPair.image)}</div>
    </figure>
  );
  return (
    <div className={restoredPair ? 'stage stage-compare' : 'stage'}>
      <div className={restoredPair ? 'stage-restore' : 'stage-original'}>
        {originalFigure}
        {restoredFigure}
      </div>
    </div>
  );
}
