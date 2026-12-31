import { useRef, useState } from 'react';
import { Icon } from '../../../components/Icon';
import { Bone, LoadingStatus } from '../../../components/Skeleton';
import { CloseButton, Dialog } from '../../components/Dialog';
import { PageData } from '../../components/PageData';
import { api, imageOf, type Picture } from '../../data/api';
import type { RecordOfMerge, Selection } from '../../data/duplicates';
import { codeOf, count, dateOf, nameOf, timeOf, weightOf } from '../../format';

function PickerSkeleton() {
  return (
    <>
      <LoadingStatus>正在读取在架图片…</LoadingStatus>
      <div className="picker-list skeleton" aria-hidden="true">
        {Array.from({ length: 10 }, (_, i) => (
          <div className="row-button" key={i}>
            <Bone width={52} height={52} radius={12} />
            <div className="sk-pair-text"><Bone width={i % 2 ? 116 : 80} /><Bone width={138} height={10} /></div>
          </div>
        ))}
      </div>
    </>
  );
}

interface CompareProps {
  pair: Selection;
  score?: string;
  keep?: number;
  choose?: (id: number) => void;
}

export function Compare({ pair, score, keep, choose }: CompareProps) {
  const { a, b } = pair;
  return (
    <div className="duplicate-compare">
      {[pair.a, pair.b].map((pic) => (
        <figure key={pic.id} data-selected={keep === pic.id}>
          {choose && (
            <button className="keep-photo" type="button" aria-pressed={keep === pic.id}
              onClick={() => choose(pic.id)}>{keep === pic.id ? '保留这张' : '留这张'}</button>
          )}
          <a href={imageOf(pic.id, 'original', pic.digest)} target="_blank" rel="noreferrer" title="看原图">
            <img src={imageOf(pic.id, 640, pic.digest)} alt={nameOf(pic)} />
          </a>
          <figcaption>
            <h3 className="title-small">{nameOf(pic)}</h3>
            <p className="muted number">
              {pic.name && <span className="picture-code">{codeOf(pic.id)}</span>}
              <span data-diff={a.width !== b.width || a.height !== b.height || a.bytes !== b.bytes}>{pic.width}×{pic.height} · {weightOf(pic.bytes)}</span>
            </p>
            <p className="compare-stats">
              <span data-diff={a.series !== b.series}>{pic.series ?? '没有合集'}</span>
              <span data-diff={a.likes !== b.likes}>{count(pic.likes)} 赞</span>
              <span>{dateOf(pic.created_at)}</span>
            </p>
            <p className="muted" data-diff={a.tag.join('、') !== b.tag.join('、')}>{pic.tag.join('、') || '没有标签'}</p>
          </figcaption>
        </figure>
      ))}
      {score && <span className="pair-score"><small>相似度</small>{score}</span>}
    </div>
  );
}

interface PickerProps {
  close: () => void;
  choose: (pair: Selection) => void;
}

export function ManualPicker({ close, choose }: PickerProps) {
  const ref = useRef<HTMLDialogElement>(null);
  const [query, setQuery] = useState('');
  const [picked, setPicked] = useState<Picture[]>([]);
  function toggle(pic: Picture) {
    setPicked((items) => items.includes(pic) ? items.filter((item) => item !== pic) : [...items, pic]);
  }

  return (
    <Dialog ref={ref} className="dialog duplicate-picker" aria-label="手动选图" onClosed={close}>
      <div className="dialog-head"><h2>手动选图</h2><CloseButton /></div>
      <div className="dialog-body">
        <label className="search">
          <Icon name="search" />
          <input type="search" aria-label="搜索在架图片" placeholder="搜索编号、名称、合集或标签"
            value={query} onChange={(event) => setQuery(event.target.value)} />
        </label>
        <div className="picks" aria-label="已选图片">
          {picked.map((pic) => (
            <button key={pic.id} className="pick" onClick={() => toggle(pic)}>{codeOf(pic.id)} ×</button>
          ))}
        </div>
        <PageData read={api.pictures} skeleton={<PickerSkeleton />}>
          {(all) => {
            const text = query.trim().toLowerCase();
            const pictures = all.filter((p) => !p.deleted && [codeOf(p.id), p.name, p.series, ...p.tag]
              .some((v) => v?.toLowerCase().includes(text)));
            return (
              <div className="picker-list">
                {pictures.length === 0 && <p className="muted">没有找到在架图片</p>}
                {pictures.map((pic) => (
                  <button key={pic.id} className="row-button" aria-pressed={picked.includes(pic)}
                    disabled={picked.length === 2 && !picked.includes(pic)} onClick={() => toggle(pic)}>
                    <img src={imageOf(pic.id, 320, pic.digest)} loading="lazy" alt="" />
                    <span><b>{nameOf(pic)}</b><small>{codeOf(pic.id)} · {pic.width}×{pic.height}</small></span>
                  </button>
                ))}
              </div>
            );
          }}
        </PageData>
        <div className="dialog-foot">
          <button className="button" disabled={picked.length !== 2} onClick={() => choose({ a: picked[0], b: picked[1] })}>
            比较图片（{picked.length}/2）
          </button>
        </div>
      </div>
    </Dialog>
  );
}

export function History({ items, onUndo }: { items: RecordOfMerge[]; onUndo: (id: number) => void }) {
  if (!items.length) return <section className="empty"><h1 className="title-large">还没有合并记录</h1>
    <p>合并图片后，可以在这里查看记录和撤销合并。</p></section>;

  return (
    <section className="merge-history">
      <p className="muted">同一张主图有多次合并时，请从最近一次开始撤销。</p>
      {items.map((item) => (
        <div className="merge-row" key={item.id}>
          <div>
            <h2 className="title-small">{codeOf(item.source_id)} → {codeOf(item.target_id)}</h2>
            <p className="muted number">#{item.id} · {timeOf(item.created_at)} 合并</p>
          </div>
          {item.undone_at ? <span className="muted">{timeOf(item.undone_at)} 已撤销</span> :
            <button className="button button-quiet button-small" onClick={() => onUndo(item.id)}>预览撤销</button>}
        </div>
      ))}
    </section>
  );
}
