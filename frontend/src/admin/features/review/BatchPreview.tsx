import { useRef, useState } from 'react';
import { Dialog, DialogHeader } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import { waitingImageOf, type Labels } from '../../data/api';
import { count } from '../../format';
import { REASONS } from './desk';
import { assessment, remarkOn } from './opinion';
import type { Plan } from './batch';
import { observeThumbnail } from './thumbnail';

export interface Preview {
  title: string;
  kind: 'accept' | 'reject' | 'edit';
  plan: readonly Plan[];
}

const summary = (labels: Labels) => [labels.tag.join('、') || '无标签', labels.series || '无合集'].join(' · ');

export function BatchPreview({ preview, close, confirm }: {
  preview: Preview;
  close: () => void;
  confirm: (reason: string | null) => Promise<void>;
}) {
  const ref = useRef<HTMLDialogElement>(null);
  const [reason, setReason] = useState('');
  const { kind, title, plan } = preview;
  return (
    <Dialog ref={ref} className="dialog batch-confirm" onClosed={close} aria-label={title}>
      <DialogHeader icon="review">{title} · {count(plan.length)} 张</DialogHeader>
      <div className="dialog-body wall-body">
        {kind === 'reject' ? (
          <div className="picks">
            <span>退回原因</span>
            {REASONS.map((text) => <button type="button" className="pick" aria-pressed={reason === text}
              key={text} onClick={() => setReason(text)}>{text}</button>)}
          </div>
        ) : <p className="muted">{kind === 'edit' ? '仅更新待审草稿，图片不会通过。' :
          '确认后将收录原图。请核对名称、标签、重复和修复提示。模型建议仅供参考。撤销通过会下架图片。'}</p>}
        <div className="batch-preview">
          {plan.map(({ entry, before, after }) => (
            <div key={entry.digest}>
              <img ref={observeThumbnail} data-src={waitingImageOf(entry.digest)} alt={entry.name} decoding="async" />
              <b>{before.name || '未命名'}</b>
              <small>{summary(before)}</small>
              {entry.suggestion && <small>模型建议 · {assessment[entry.suggestion.answer]}</small>}
              {kind === 'edit' && <small>→ {summary(after)}</small>}
              {remarkOn(entry) && <small className="problem">{remarkOn(entry)}</small>}
            </div>
          ))}
        </div>
      </div>
      <div className="dialog-foot button-pair">
        <button data-close className="button button-quiet" type="button">取消</button>
        <PressButton className="button" disabled={kind === 'reject' && !reason}
          onPress={() => confirm(reason || null)}>确认{title}</PressButton>
      </div>
    </Dialog>
  );
}
