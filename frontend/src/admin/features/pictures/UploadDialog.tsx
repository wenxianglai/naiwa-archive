// 图片页的上传弹窗，每个文件一行。文件和入队的事在 uploads.ts。
import type { FocusEvent, KeyboardEvent } from 'react';
import { memo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { Link } from 'react-router-dom';
import { Icon } from '../../../components/Icon';
import { CloseButton, Dialog } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import { chooseFiles } from '../../data/files';
import { readStatus } from '../../data/status';
import { codeOf, count } from '../../format';
import { useDrop } from '../../hooks';
import { isEnter, LONGEST_NAME } from '../../labels';
import { afterMessage, say, tell } from '../../messages';
import { takeBack } from '../review/intake';
import type { Upload, UploadRow } from './uploads';
import { hideUpload, openUploads, showUpload } from './uploads';

const NEW_SERIES = ' '; // 选了“新合集…”。合集的名字不会是一个空格

/** 打开着的上传弹窗。上传到一半时可以离开图片页，所以它们不在那个页面里 */
export function UploadDialogs() {
  return openUploads.use().map((upload) => <UploadDialog key={upload.key} upload={upload} />);
}

function UploadDialog({ upload }: { upload: Upload }) {
  const { rows, series, isSending } = upload.state.use();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const chooseRef = useRef<HTMLButtonElement>(null);
  const listRef = useRef<HTMLDivElement>(null);
  const checking = rows.filter(({ state }) => state === 'checking').length;
  const ready = rows.filter(({ state }) => state === 'ready').length;
  useDrop(upload.addFiles, dialogRef);

  async function send() {
    const { uploaded, failed, lost } = await upload.send();
    if (upload.state.get().rows.length === 0) dialogRef.current?.close();
    // 上传时把弹窗关掉了，就看不到哪些没有收下，所以再打开它
    if (failed > 0) showUpload(upload);
    const added = uploaded.filter((row) => row.added).length;
    const existing = uploaded.length - added;
    const result = `已加入待审核 ${count(added)} 张` + (existing ? `，另有 ${count(existing)} 张已在队列` : '');
    if (added) void readStatus().catch(() => {});
    if (lost) {
      const text = `${result}，还有 ${count(failed)} 张未上传。${lost.message}`;
      afterMessage(() => tell(text, { isProblem: true }));
    } else if (uploaded.length === 0) {
      afterMessage(() => tell(`${count(failed)} 张图片未加入队列，原因写在图片下面`, { isProblem: true }));
    } else {
      const rest = failed > 0 ? `，${count(failed)} 张没有成功` : '';
      const undo = async () => {
        const { removed, restored } = await takeBack({ pictures: uploaded });
        void readStatus().catch(() => {});
        say(`已从待审核移除 ${count(removed)} 张，撤销 ${count(restored)} 条清单标注`);
      };
      afterMessage(() => say(result + rest, uploaded.some((row) => row.added || row.draft) ? undo : undefined));
    }
  }

  function handleClosed() {
    hideUpload(upload);
    const { rows: now, isSending } = upload.state.get();
    const left = now.filter(({ state }) => state !== 'locked').length;
    if (left > 0 && !isSending) say(`关掉了，还有 ${count(left)} 张没有上传`, () => showUpload(upload));
  }

  /** 移除一行以后，焦点交给下一行的同一个按钮 */
  function handleRemove(key: number) {
    const at = upload.state.get().rows.findIndex((row) => row.key === key);
    flushSync(() => upload.remove(key));
    const buttons = listRef.current?.querySelectorAll<HTMLElement>('.icon-button');
    (buttons?.[at] ?? buttons?.[at - 1] ?? chooseRef.current)?.focus();
  }

  return (
    <Dialog className="dialog dialog-upload" aria-labelledby="upload-title" ref={dialogRef} onClosed={handleClosed}>
      <div className="dialog-head">
        <h2 id="upload-title">上传图片</h2>
        <CloseButton />
      </div>
      <div className="dialog-body">
        <p className="muted upload-help">上传后可在「审核」和「跑模型」查看，人工通过后才会上架。草稿仅保存在此浏览器。</p>
        <div className="drop-grid">
          <PressButton className="drop" ref={chooseRef} onPress={async () => upload.addFiles(await chooseFiles())}>
            <Icon name="plus" />
            <span className="title-small">选图片，或者拖到这里</span>
            <span className="muted">JPG、PNG，可一次多选</span>
          </PressButton>
          <PressButton className="drop" onPress={async () => upload.addFiles(await chooseFiles({ folder: true }))}>
            <Icon name="folder" />
            <span className="title-small">上传文件夹</span>
            <span className="muted">选择整个文件夹导入</span>
          </PressButton>
        </div>
        <div ref={listRef}>
          {rows.map((row) => (
            <Row key={row.key} row={row} series={series} upload={upload} onRemove={handleRemove} />
          ))}
        </div>
        <div className="dialog-foot">
          <PressButton className="button" disabled={isSending || checking > 0 || ready === 0} onPress={send}>
            {checking > 0
              ? `正在检查 ${rows.length - checking} / ${rows.length}`
              : ready > 0
                ? `加入待审核 ${count(ready)} 张`
                : '加入待审核'}
          </PressButton>
        </div>
      </div>
    </Dialog>
  );
}

interface RowProps {
  readonly row: UploadRow;
  readonly series: readonly string[];
  readonly upload: Upload;
  readonly onRemove: (key: number) => void;
}

// 一次可以选几百个文件，只重新画变了的。upload 总是同一个，onRemove 做的事也总是一样
const Row = memo(
  function Row({ row, series, upload, onRemove }: RowProps) {
    const selectRef = useRef<HTMLSelectElement>(null);
    const [isBroken, setIsBroken] = useState(false); // 不是图片，或者坏了
    const isLocked = row.state === 'locked';
    const disabled = row.isSending || row.state === 'checking';

    function handleSeries(value: string) {
      upload.edit(row.key, value === NEW_SERIES ? { newSeries: '' } : { series: value });
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (!isEnter(event)) return;
      event.preventDefault(); // 不然这个回车会接着把合集的列表打开
      flushSync(() => upload.finishSeries(row.key));
      selectRef.current?.focus();
    }
    function handleBlur(event: FocusEvent) {
      if (document.activeElement === event.target) return; // 只是去看别的窗口，还没有写完
      upload.finishSeries(row.key);
    }

    return (
      <div className="upload-row" role="group" aria-label={row.file.name} data-locked={isLocked || undefined}>
        {!isBroken && <img src={row.url} alt="" onError={() => setIsBroken(true)} />}
        <b className="upload-file" title={row.file.name}>
          {row.file.name}
        </b>
        {!isLocked && (
          <input
            className="upload-name"
            disabled={disabled}
            type="text"
            placeholder="给它起个名字"
            aria-label="名称"
            maxLength={LONGEST_NAME}
            value={row.name}
            onChange={(event) => upload.edit(row.key, { name: event.target.value })}
          />
        )}
        {!isLocked && (
          <input
            className="upload-tags"
            disabled={disabled}
            type="text"
            placeholder="标签，用逗号分开"
            aria-label="标签，用逗号分开"
            value={row.tags}
            onChange={(event) => upload.edit(row.key, { tags: event.target.value })}
          />
        )}
        {!isLocked && row.newSeries === null && (
          <select
            className="select"
            disabled={disabled}
            aria-label="合集"
            ref={selectRef}
            value={row.series}
            onChange={(event) => handleSeries(event.target.value)}
          >
            <option value="">没有合集</option>
            {series.map((name) => (
              <option key={name}>{name}</option>
            ))}
            <option value={NEW_SERIES}>新合集…</option>
          </select>
        )}
        {!isLocked && row.newSeries !== null && (
          <input
            className="small-input"
            disabled={disabled}
            type="text"
            placeholder="新合集"
            aria-label="新合集"
            maxLength={LONGEST_NAME}
            autoFocus
            value={row.newSeries}
            onChange={(event) => upload.edit(row.key, { newSeries: event.target.value })}
            onKeyDown={handleKeyDown}
            onBlur={handleBlur}
          />
        )}
        <button
          className="icon-button"
          type="button"
          aria-label="移除这张图片"
          disabled={row.isSending}
          onClick={() => onRemove(row.key)}
        >
          <Icon name="close" />
        </button>
        {(row.known || row.problem) && (
          <p className="problem" role="alert">
            {row.known ? <Known {...row.known} /> : row.problem}
          </p>
        )}
      </div>
    );
  },
  (before, after) => before.row === after.row && before.series === after.series,
);

/** 不离开这个窗口，别的文件还没有上传 */
function Known({ id, deleted }: { id: number; deleted?: boolean }) {
  return (
    <>
      馆里已经有这张图片{' '}
      <Link to={`/pictures/${codeOf(id)}`} target="_blank">
        {codeOf(id)}
      </Link>
      {deleted && '，已下架'}
    </>
  );
}
