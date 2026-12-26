// 审核页右边的一栏：写合集和标签，通过或者退回。
import { Link } from 'react-router-dom';
import { Icon } from '../../../components/Icon';
import { LabelEditor, Pick } from '../../components/LabelEditor';
import { PressButton } from '../../components/PressButton';
import type { Entry } from '../../data/api';
import { useDraft } from '../../data/drafts';
import { names } from '../../data/library';
import { codeOf, sizeOf, weightOf } from '../../format';
import {
  accept,
  askReason,
  changeForm,
  desk,
  pickReason,
  REASONS,
  reject,
  reopenShown,
  stopAsking,
} from './desk';
import { doubtAbout, isModelsReason } from './opinion';

export function ReviewForm({ entry }: { entry: Entry }) {
  if (entry.state === 'accepted') {
    const code = codeOf(entry.meme!);
    return (
      <div className="form" data-state="accepted">
        <p>
          已通过{' '}
          <b className="number" id="accepted-code">
            {code}
          </b>
        </p>
        <Link className="text-button" id="accepted-link" to={`/pictures/${code}`}>
          在图片页查看
        </Link>
      </div>
    );
  }
  if (entry.state === 'rejected') {
    return (
      <div className="form" data-state="rejected">
        <p>
          退回原因：<span id="rejected-reason">{entry.reason}</span>
        </p>
        {isModelsReason(entry) && <p className="muted">模型觉得不是奶蛙，不对就重新审核</p>}
        <PressButton className="button button-quiet" id="reopen" onPress={reopenShown}>
          重新审核
        </PressButton>
      </div>
    );
  }
  return <WaitingForm entry={entry} />;
}

function WaitingForm({ entry }: { entry: Entry }) {
  const { images, form, formNumber, wasWriting, isAsking } = desk.use();
  const allNames = names.use();
  const draft = useDraft(entry.digest);
  const doubt = doubtAbout(entry);
  const opinion = [
    entry.model?.answer === 'yes' && '模型觉得是奶蛙',
    entry.model?.series && !draft && '合集和标签是模型选的，不对就改', // 改过以后，就不是模型选的了
  ].filter(Boolean);

  return (
    <div className="form" data-state="waiting">
      {doubt && (
        <p className="warn" id="warning">
          <Icon name="info" />
          {doubt.text}
        </p>
      )}
      {opinion.length > 0 && (
        <p className="muted" id="opinion">
          {opinion.join('。')}
        </p>
      )}

      <div id="labels">
        <LabelEditor
          key={formNumber}
          names={allNames}
          form={form}
          autoFocus={wasWriting}
          onChange={changeForm}
        />
      </div>

      <dl className="facts">
        <dt>文件</dt>
        <dd id="fact-name">{entry.name}</dd>
        <dt>尺寸</dt>
        <dd className="number" id="fact-size">
          {sizeOf(images[0])}
        </dd>
        <dt>大小</dt>
        <dd className="number" id="fact-bytes">
          {weightOf(entry.bytes)}
        </dd>
      </dl>

      {isAsking ? (
        <RejectPanel />
      ) : (
        <div className="button-pair" id="decide">
          <button className="button button-danger" type="button" id="open-reject" onClick={askReason}>
            退回
          </button>
          <PressButton className="button" id="accept" onPress={accept}>
            通过
          </PressButton>
        </div>
      )}
    </div>
  );
}

function RejectPanel() {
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
        <PressButton className="button button-danger" id="confirm-reject" onPress={reject}>
          退回
        </PressButton>
      </div>
      <p className="problem" id="reason-problem" role="alert">
        {problem}
      </p>
    </div>
  );
}
