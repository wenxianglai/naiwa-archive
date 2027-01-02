import { Bone, LoadingStatus } from '../../components/Skeleton';

export function HistoryPageSkeleton({ messages }: { messages: boolean }) {
  return (
    <div className={messages ? 'inbox' : 'submission-page'}>
      <div className="skeleton" aria-hidden="true">
        <div className="inbox-heading">
          <Bone width={44} height={44} />
          <Bone width={110} height={22} />
        </div>
        {messages ? (
          <>
            <div className="inbox-categories">
              {[74, 68, 110, 92].map((w) => <Bone key={w} width={w} height={44} />)}
            </div>
            <div className="inbox-tools"><Bone width={92} /></div>
          </>
        ) : (
          <>
            <div className="submission-picker">
              <Bone width={36} height={36} />
              <Bone width={208} height={16} />
              <Bone width={124} height={44} />
            </div>
            <div className="submission-heading"><Bone width={108} height={22} /><Bone width={44} /></div>
          </>
        )}
      </div>
      <HistorySkeleton messages={messages} />
    </div>
  );
}

export function HistorySkeleton({ messages }: { messages: boolean }) {
  return (
    <>
      <LoadingStatus />
      <div className="skeleton history-wait" aria-hidden="true">
        {Array.from({ length: 6 }, (_, i) => (
          <div key={i} className={messages ? 'inbox-row' : 'submission-row'}>
            {messages ? <span className="inbox-face sk" /> : <span className="submission-stub" />}
            <div className="history-lines">
              <Bone width={i % 2 ? 108 : 84} height={14} />
              <Bone width={messages ? 180 : 122} />
              {messages && <Bone width={92} height={10} />}
            </div>
            {messages ? <span className="inbox-thumb" /> : <Bone width={60} />}
          </div>
        ))}
      </div>
    </>
  );
}
