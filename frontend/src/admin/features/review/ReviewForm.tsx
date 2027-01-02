import { RestoreButton } from '../../components/RestoreButton';
import { Link } from 'react-router-dom';
import { Pick } from '../../components/LabelEditor';
import { PressButton } from '../../components/PressButton';
import type { Entry, Names } from '../../data/api';
import { canRestore } from '../../data/status';
import { codeOf, restoreReason } from '../../format';
import {
  accept,
  askReason,
  markRestore,
  changeForm,
  desk,
  pickReason,
  REASONS,
  reject,
  reopenShown,
  reviewGuard,
  stopAsking,
} from './desk';
import { assessment, isModelsReason } from './opinion';
import { QueueLabels } from './QueueControls';
import { useAnalysis } from './useAnalysis';

interface ReviewFormProps {
  entry: Entry;
  choices: Names;
}

export function ReviewRestore({ entry }: { entry: Entry }) {
  const { form, isAsking, tab } = desk.use();
  const enabled = canRestore.use();
  if (!enabled || isAsking || tab !== 'waiting' || entry.state !== 'waiting') return null;
  return (
    <RestoreButton key={entry.digest} source={entry} buttonClassName="button button-small stage-restore-button"
      canPress={reviewGuard(entry, { form })} onChecked={markRestore} onApply={accept} />
  );
}

export function ReviewForm({ entry, choices }: ReviewFormProps) {
  if (entry.state === 'accepted') return <AcceptedForm entry={entry} />;
  if (entry.state === 'rejected') {
    return (
      <div className="form" data-state="rejected">
        <p className="notice-enter" key={entry.reason}>
          退回原因：<span id="rejected-reason">{entry.reason}</span>
        </p>
        {isModelsReason(entry) && <p className="muted">模型觉得不是奶蛙，不对就重新审核</p>}
        <PressButton className="button button-quiet" id="reopen" canPress={reviewGuard(entry)} onPress={reopenShown}>
          重新审核
        </PressButton>
      </div>
    );
  }
  return <WaitingForm entry={entry} choices={choices} />;
}

function AcceptedForm({ entry }: { entry: Entry }) {
  const { isAsking } = desk.use();
  const code = codeOf(entry.meme!);
  return (
    <div className="form" data-state="accepted">
      <p className="notice-enter" key={code}>
        已通过{' '}
        <b className="number" id="accepted-code">
          {code}
        </b>
      </p>
      <Link className="text-button" id="accepted-link" to={`/pictures/${code}`}>
        在图片页查看
      </Link>
      {isAsking ? (
        <>
          <p className="muted">退回后会同时下架这张已通过的图片。</p>
          <RejectPanel entry={entry} />
        </>
      ) : (
        <PressButton className="button button-quiet" id="open-reject" aria-keyshortcuts="r" canPress={reviewGuard(entry)} onPress={askReason}>
          退回
        </PressButton>
      )}
    </div>
  );
}

function WaitingForm({ entry, choices }: ReviewFormProps) {
  const { form, formNumber, wasWriting, isAsking } = desk.use();
  const canApprove = reviewGuard(entry, { form });
  const restoreEnabled = canRestore.use();
  const progress = useAnalysis(entry.digest);
  const { suggestion } = entry;
  return (
    <div className="form" data-state="waiting">
      {progress && <div className="analysis-status" role="status">
        <span className="analysis-progress" aria-hidden="true" />{progress}
      </div>}
      {suggestion && (
        <details className="model-suggestion" key={entry.digest}>
          <summary>模型建议 · {assessment[suggestion.answer]}（仅供参考）</summary>
          <dl className="facts">
            <dt>名称</dt><dd>{suggestion.name || '无建议'}</dd>
            <dt>合集</dt><dd>{suggestion.series || '无建议'}</dd>
            <dt>标签</dt><dd>{suggestion.tag.join('、') || '无建议'}</dd>
          </dl>
        </details>
      )}

      <div id="labels">
        <QueueLabels
          key={formNumber}
          names={choices}
          form={form}
          autoFocus={wasWriting}
          onChange={changeForm}
        />
      </div>

      {!isAsking && !!entry.restore_issues?.length && (
        <p className="muted" role="status">
          疑似{restoreReason(entry.restore_issues)}。{restoreEnabled && '可先查看修复效果。'}核对后可直接通过原图。
        </p>
      )}
      {isAsking ? (
        <RejectPanel entry={entry} />
      ) : entry.restored && restoreEnabled ? (
        <div className="decide-stack">
          <PressButton className="button" id="accept-restored" aria-keyshortcuts="a"
            canPress={reviewGuard(entry, { form, restored: entry.restored })} onPress={() => accept(entry.restored)}>
            通过修复图
          </PressButton>
          <div className="button-pair" id="decide">
            <PressButton className="button button-quiet" id="open-reject" aria-keyshortcuts="r" canPress={reviewGuard(entry)} onPress={askReason}>
              退回
            </PressButton>
            <PressButton className="button button-quiet" id="accept" canPress={canApprove} onPress={() => accept()}>
              通过原图
            </PressButton>
          </div>
        </div>
      ) : (
        <div className="button-pair" id="decide">
          <PressButton className="button button-quiet" id="open-reject" aria-keyshortcuts="r" canPress={reviewGuard(entry)} onPress={askReason}>
            退回
          </PressButton>
          <PressButton className="button" id="accept" canPress={canApprove} aria-keyshortcuts="a" onPress={() => accept()}>
            通过
          </PressButton>
        </div>
      )}
    </div>
  );
}

function RejectPanel({ entry }: { entry: Entry }) {
  const { reason, problem } = desk.use();

  return (
    <div className="reject" id="reject">
      <span className="label" id="why">
        为什么退回
      </span>
      <div className="picks" id="reasons" role="group" aria-labelledby="why">
        {REASONS.map((name) => (
          <Pick key={name} isChosen={name === reason} onClick={() => pickReason(name)}>
            {name}
          </Pick>
        ))}
      </div>
      <div className="button-pair">
        <button className="button button-quiet" type="button" id="cancel-reject" onClick={stopAsking}>
          取消
        </button>
        <PressButton className="button button-danger" id="confirm-reject"
          canPress={reviewGuard(entry, { reason })} onPress={reject}>
          退回
        </PressButton>
      </div>
      <p className="problem" id="reason-problem" role="alert">
        {problem && <span className="notice-text" key={problem}>{problem}</span>}
      </p>
    </div>
  );
}
