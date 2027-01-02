import { useMemo, useRef, useState } from 'react';
import { Icon } from '../../../components/Icon';
import { Dialog, DialogHeader } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import { api } from '../../data/api';
import { useDraftVersion } from '../../data/drafts';
import {
  applyDrafts, collectDrafts, draftFile, previewDrafts, readDraftFile, type DraftRecord, type Preview,
} from '../../data/draftTransfer';
import { count } from '../../format';
import { desk, refreshAfterDrafts } from '../review/desk';

function download(file: File) {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(file);
  link.download = file.name;
  link.click();
  window.setTimeout(() => URL.revokeObjectURL(link.href), 30_000);
}

export function DraftButton() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <button className="intake-action" type="button" aria-haspopup="dialog" onClick={() => setOpen(true)}>
        <span className="intake-icon"><Icon name="pencil" /></span>
        <span>草稿</span>
        <Icon name="chevron-right" />
      </button>
      {open && <DraftDialog onClosed={() => setOpen(false)} />}
    </>
  );
}

function DraftDialog({ onClosed }: { onClosed: () => void }) {
  const ref = useRef<HTMLDialogElement>(null);
  const [importing, setImporting] = useState(false);
  return (
    <Dialog className="dialog draft-dialog" ref={ref} aria-labelledby="draft-title" onClosed={onClosed}
      onKeyDown={(event) => event.stopPropagation()}
      onDragOver={(event) => event.preventDefault()} onDrop={(event) => event.preventDefault()}>
      <DialogHeader icon="review" id="draft-title">审核草稿</DialogHeader>
      <div className="dialog-body">
        <div className="tabs" role="group" aria-label="草稿操作">
          <button type="button" aria-pressed={!importing} onClick={() => setImporting(false)}>导出草稿</button>
          <button type="button" aria-pressed={importing} onClick={() => setImporting(true)}>导入草稿</button>
        </div>
        {importing ? <ImportDrafts /> : <ExportDrafts />}
      </div>
    </Dialog>
  );
}

function ExportDrafts() {
  const { entries } = desk.use();
  const revision = useDraftVersion();
  const snapshot = useMemo(() => {
    try { return collectDrafts(entries); }
    catch (error) { return (error as Error).message; }
  }, [entries, revision]);
  if (typeof snapshot === 'string') return <p role="alert" className="problem">{snapshot}</p>;
  const { records, invalid, unmatched } = snapshot;
  return (
    <>
      <p className="muted">导出此浏览器在当前后台地址保存的全部草稿，不受筛选影响。文件中不含图片。</p>
      <dl className="draft-summary">
        <dt>可导出草稿</dt><dd>{count(records.length)} 条</dd>
        <dt>已添加标签</dt><dd>{count(records.filter((draft) => draft.tag.length).length)}</dd>
        <dt>已设合集</dt><dd>{count(records.filter((draft) => draft.series).length)}</dd>
        <dt>未匹配图片（仍导出）</dt><dd>{count(unmatched)}</dd>
      </dl>
      {invalid.length > 0 && <Details title="损坏的草稿会保留在本地，不导出" items={invalid} />}
      <div className="dialog-foot">
        <PressButton className="button" disabled={!records.length} onPress={() => download(draftFile(records))}>
          导出 {count(records.length)} 条草稿
        </PressButton>
      </div>
    </>
  );
}

function Details({ title, items }: { title: string; items: readonly string[] }) {
  const [limit, setLimit] = useState(30);
  if (!items.length) return null;
  return (
    <details>
      <summary>{title} <span className="badge">{count(items.length)}</span></summary>
      <ul>{items.slice(0, limit).map((item, i) => <li key={i}>{item}</li>)}</ul>
      {items.length > limit && <button type="button" className="text-button" onClick={() => setLimit(limit + 30)}>
        再显示 30 条
      </button>}
    </details>
  );
}

function Values({ draft }: { draft: DraftRecord }) {
  return (
    <div>
      <b>{draft.name === undefined ? '沿用默认名称' : draft.name ?? '已清空名称'}</b>
      <p>{draft.tag.join('、') || '无标签'}</p>
      <p className="muted">{draft.series ? '合集 · ' + draft.series : '无合集'}</p>
    </div>
  );
}

const issues = (items: Preview['invalid']) => items.map(({ title, reason }) => title + ' · ' + reason);

function ImportDrafts() {
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File>();
  const [plan, setPlan] = useState<Preview>();
  const [selected, setSelected] = useState(new Set<string>());
  const [result, setResult] = useState<ReturnType<typeof applyDrafts>>();
  const [problem, setProblem] = useState('');
  const [busy, setBusy] = useState(false);
  const changes = plan ? [...plan.additions, ...plan.conflicts.filter(({ incoming }) => selected.has(incoming.digest))] : [];

  async function preview(chosen: File) {
    setFile(chosen);
    setProblem('');
    setResult(undefined);
    setPlan(undefined);
    setSelected(new Set());
    setBusy(true);
    try {
      const records = await readDraftFile(chosen);
      const { pictures } = await api.inbox();
      setPlan(previewDrafts(records, pictures, desk.get().accepting));
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  async function confirm() {
    setBusy(true);
    setProblem('');
    try {
      const { pictures } = await api.inbox();
      // 等待网络期间关闭或切换到导出页，取消这次写入。
      if (!input.current?.closest('dialog')?.open) return;
      setResult(applyDrafts(changes, pictures, desk.get().accepting));
      await refreshAfterDrafts(pictures);
    } catch (error) {
      setProblem((error as Error).message);
    } finally {
      setBusy(false);
    }
  }

  function toggle(digest: string) {
    const next = new Set(selected);
    if (!next.delete(digest)) next.add(digest);
    setSelected(next);
  }

  return (
    <>
      <p className="muted">按图片内容匹配，只更新待审核图片的本地草稿，不会通过或退回图片。</p>
      <input type="file" hidden ref={input} accept=".json,application/json" onChange={(event) => {
        const chosen = event.target.files?.[0];
        event.target.value = '';
        if (chosen) void preview(chosen);
      }} />
      <div className="draft-file">
        <span title={file?.name}>{file?.name ?? '选择导出的 JSON 文件'}</span>
        <button type="button" className="button button-small button-quiet" disabled={busy} onClick={() => input.current?.click()}>
          {file ? '重新选择' : '选择文件'}
        </button>
      </div>
      {problem && <p role="alert" className="problem">{problem}</p>}
      {busy && <p role="status">正在核对待审核队列…</p>}
      {result ? (
        <>
          <p role="status">已导入 {count(result.saved)} 条草稿，未写入 {count(result.failed.length)} 条。</p>
          <Details title="未写入的草稿" items={issues(result.failed)} />
          <div className="dialog-foot button-pair">
            {!!result.failed.length && file && <PressButton className="button button-quiet" disabled={busy}
              onPress={() => preview(file)}>重新预览</PressButton>}
            <button className="button" data-close type="button">完成</button>
          </div>
        </>
      ) : plan && (
        <>
          <dl className="draft-summary draft-totals" aria-label="导入预览">
            <dt>可新增</dt><dd>{count(plan.additions.length)}</dd>
            <dt>与本地相同</dt><dd>{count(plan.same.length)}</dd>
            <dt>内容冲突</dt><dd>{count(plan.conflicts.length)}</dd>
          </dl>
          <Details title="新增草稿" items={plan.additions.map(({ title }) => title)} />
          <Details title="未找到图片，跳过" items={plan.missing} />
          <Details title="已处理或正在通过，跳过" items={plan.decided} />
          <Details title="无效记录，跳过" items={issues(plan.invalid)} />
          {!!plan.conflicts.length && (
            <section>
              <div className="draft-heading">
                <h3 className="title-small">内容冲突</h3>
                <PressButton className="text-button" onPress={() => download(draftFile(plan.conflicts.map(({ local }) => local)))}>
                  备份冲突项的本地草稿
                </PressButton>
              </div>
              <p className="muted">默认保留本地草稿。勾选后会替换这张图片的名称、标签和合集。</p>
              {plan.conflicts.map(({ title, incoming, local }) => (
                <div className="draft-conflict" key={incoming.digest}>
                  <b>{title}</b>
                  <div className="draft-compare">
                    <div><small>本地草稿</small><Values draft={local} /></div>
                    <div><small>导入草稿</small><Values draft={incoming} /></div>
                  </div>
                  <label>
                    <input type="checkbox" disabled={busy} checked={selected.has(incoming.digest)}
                      aria-label={'使用导入草稿替换 ' + title} onChange={() => toggle(incoming.digest)} />
                    使用导入草稿
                  </label>
                </div>
              ))}
            </section>
          )}
          <div className="dialog-foot">
            <PressButton className="button" disabled={busy || !changes.length} onPress={confirm}>
              {changes.length ? '导入 ' + count(changes.length) + ' 条草稿' : '没有待导入的草稿'}
            </PressButton>
          </div>
        </>
      )}
    </>
  );
}
