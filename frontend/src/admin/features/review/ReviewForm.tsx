import { Link } from 'react-router-dom';
import { Icon } from '../../../components/Icon';
import { Pick } from '../../components/LabelEditor';
import { PressButton } from '../../components/PressButton';
import { RestoreButton } from '../../components/RestoreButton';
import type { Entry, Names } from '../../data/api';
import { codeOf, sizeOf, weightOf } from '../../format';
import {
  accept,
  askReason,
  changeForm,
  desk,
  markRestore,
  pickReason,
  REASONS,
  reject,
  reopenShown,
  stopAsking,
} from './desk';
import { doubtAbout, isModelsReason, isSuggested, numberedSize } from './opinion';
import { labelsIn } from '../../labels';
import { QueueLabels } from './QueueControls';
import { useAnalysis } from './useAnalysis';

interface ReviewFormProps {
  entry: Entry;
  choices: Names;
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
        <PressButton className="button button-quiet" id="reopen" onPress={reopenShown}>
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
          <RejectPanel />
        </>
      ) : (
        <button className="button button-danger" type="button" id="open-reject" aria-keyshortcuts="r" onClick={askReason}>
          退回
        </button>
      )}
    </div>
  );
}

function WaitingForm({ entry, choices }: ReviewFormProps) {
  const { images, form, formNumber, wasWriting, isAsking } = desk.use();
  const progress = useAnalysis(entry.digest);
  const doubt = doubtAbout(entry);
  const opinion = [
    entry.model?.answer === 'yes' && '模型觉得是奶蛙',
    (entry.similar || entry.twin) && entry.model?.answer === 'no' && '模型觉得不是奶蛙',
    (entry.similar || entry.twin) && entry.model?.answer === 'unsure' && '模型说不准是不是奶蛙',
    isSuggested(entry, labelsIn(form)) &&
      (entry.model?.tag.length ? '已推荐合集和标签，可以修改' : '已推荐合集，可以修改'),
    progress,
  ].filter(Boolean);

  return (
    <div className="form" data-state="waiting">
      {doubt && (
        <p className="warn notice-enter" key={doubt.text} id="warning">
          <Icon name="info" />
          {doubt.text}
        </p>
      )}
      {opinion.length > 0 && (
        <p className="muted" id="opinion" role="status">
          {opinion.join('。')}
        </p>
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

      <dl className="facts">
        <dt>文件</dt>
        <dd id="fact-name">{entry.name}</dd>
        <dt>尺寸</dt>
        <dd className="number" id="fact-size">
          {images ? sizeOf(images.original) : ''}
        </dd>
        <dt>大小</dt>
        <dd className="number" id="fact-bytes">
          {numberedSize(entry) ?? weightOf(entry.bytes)}
        </dd>
        {!isAsking && (
          <>
            <dt>修复</dt>
            <dd>
              <RestoreButton key={entry.digest} source={entry} onChecked={markRestore} onApply={accept} />
            </dd>
          </>
        )}
      </dl>

      {isAsking ? (
        <RejectPanel />
      ) : entry.restored ? (
        <div className="decide-stack">
          <PressButton className="button" id="accept-restored" aria-keyshortcuts="a" onPress={() => accept(entry.restored)}>
            通过修复图
          </PressButton>
          <div className="button-pair" id="decide">
            <button className="button button-danger" type="button" id="open-reject" aria-keyshortcuts="r" onClick={askReason}>
              退回
            </button>
            <PressButton className="button button-quiet" id="accept" onPress={() => accept()}>
              通过原图
            </PressButton>
          </div>
        </div>
      ) : (
        <div className="button-pair" id="decide">
          <button className="button button-danger" type="button" id="open-reject" aria-keyshortcuts="r" onClick={askReason}>
            退回
          </button>
          <PressButton className="button" id="accept" aria-keyshortcuts="a" onPress={() => accept()}>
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
        {problem && <span className="notice-text" key={problem}>{problem}</span>}
      </p>
    </div>
  );
}
