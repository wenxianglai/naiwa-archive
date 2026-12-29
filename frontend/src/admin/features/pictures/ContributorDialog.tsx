import { useEffect, useRef, useState } from 'react';
import { Bone, LoadingStatus } from '../../../components/Skeleton';
import { Avatar } from '../../components/Avatar';
import { CloseButton, Dialog } from '../../components/Dialog';
import { PressButton } from '../../components/PressButton';
import { api, type Picture, type User } from '../../data/api';
import { readLibrary } from '../../data/library';
import { codeOf, count } from '../../format';
import { say } from '../../messages';

interface ContributorDialogProps {
  readonly selected: readonly Picture[];
  readonly onClosed: () => void;
  readonly onSaved?: () => Promise<void>;
}

export function ContributorDialog({ selected, onClosed, onSaved }: ContributorDialogProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [snapshot] = useState(selected);
  const shown = snapshot.filter((picture) => !picture.deleted);
  const skipped = snapshot.length - shown.length;
  const credited = shown.filter((picture) => picture.contributor_id != null);
  const [users, setUsers] = useState<readonly User[]>();
  const [problem, setProblem] = useState('');
  const [round, setRound] = useState(0);
  const [words, setWords] = useState('');
  // 没选、取消归属、指定账号是三种不同操作。
  const [target, setTarget] = useState<User | null>();
  const [confirmed, setConfirmed] = useState(false);

  useEffect(() => {
    let active = true;
    api.users().then(
      (list) => active && setUsers(list),
      (error: Error) => active && setProblem(error.message),
    );
    return () => {
      active = false;
    };
  }, [round]);

  function choose(user: User | null | undefined) {
    setTarget(user);
    setConfirmed(false);
  }

  const query = words.trim().toLowerCase();
  const matches = users?.filter(({ username, id }) =>
    query.startsWith('#') ? String(id) === query.slice(1) : String(id) === query || username.toLowerCase().includes(query),
  );
  const changed = target === undefined ? [] : shown.filter((p) => p.contributor_id !== (target?.id ?? null));
  const replaced = target ? changed.filter((p) => p.contributor_id != null).length : 0;
  const current = credited[0];
  const same = current && credited.every((p) => p.contributor_id === current.contributor_id);
  const action = target === null ? '取消归属' : '设置投稿人';
  function buttonText() {
    if (target === undefined) return '请选择投稿人或操作';
    if (!changed.length) return '归属未改变';
    if (!target) return `取消 ${count(changed.length)} 张图片的归属`;
    return `将 ${count(changed.length)} 张指定给 ${target.username} #${target.id}`;
  }

  async function save() {
    if (!changed.length || target === undefined || (replaced && !confirmed)) return;
    const rows = changed.map(({ id, digest, contributor_id }) => ({
      id, digest, previous: contributor_id, contributor_id: target?.id ?? null,
    }));
    await api.setContributors(rows);
    dialogRef.current?.close();
    await readLibrary();
    await onSaved?.();
    say(`${count(rows.length)} 张图片已${action}`, async () => {
      await api.setContributors(rows.map(({ id, digest, previous, contributor_id }) => ({
        id, digest, previous: contributor_id, contributor_id: previous,
      })));
      await readLibrary();
      say('已恢复原投稿归属');
    });
  }

  return (
    <Dialog
      className="dialog contributor-dialog"
      aria-labelledby="credit-title"
      ref={dialogRef}
      onClosed={onClosed}
      onKeyDown={(event) => {
        if (event.key === 'ArrowLeft' || event.key === 'ArrowRight') event.stopPropagation();
      }}
    >
      <div className="dialog-head">
        <h2 id="credit-title">设置投稿人</h2>
        <CloseButton />
      </div>
      <div className="dialog-body credit-body">
        <div>
          <p>
            {shown.length === 1 ? codeOf(shown[0].id) : `已选 ${count(shown.length)} 张展示中的图片`}
            {skipped > 0 && `，跳过 ${count(skipped)} 张下架图片`}
          </p>
          <p className="muted">
            {credited.length ? `${count(credited.length)} 张已指定投稿人` : '尚未指定投稿人'}
            {same && ` · ${current.contributor_name ?? ''} #${current.contributor_id}`}
          </p>
        </div>
        <input
          className="input"
          type="search"
          aria-label="搜索投稿人"
          placeholder="搜索昵称或用户编号，如 #7"
          value={words}
          onChange={(event) => {
            setWords(event.target.value);
            choose(undefined);
          }}
        />
        <div className="credit-list" role="group" aria-label="投稿人">
          {problem ? (
            <p role="alert">
              {problem}
              <button className="text-button" type="button" onClick={() => { setProblem(''); setRound(round + 1); }}>
                重试
              </button>
            </p>
          ) : !matches ? (
            <>
              <LoadingStatus>正在读取用户…</LoadingStatus>
              <div className="skeleton" aria-hidden="true">
                {Array.from({ length: 5 }, (_, i) => (
                  <div className="credit-option" key={i}>
                    <Bone width={34} height={34} />
                    <Bone width={i % 2 ? 96 : 64} />
                    <span className="muted"><Bone width={36} /></span>
                    <Bone width={18} height={18} />
                  </div>
                ))}
              </div>
            </>
          ) : !matches.length ? (
            <p className="muted" role="status">{users?.length ? '没有匹配的用户' : '暂无可选用户'}</p>
          ) : matches.map((user) => (
            <label className="credit-option" key={user.id}>
              <Avatar user={user} />
              <span>{user.username}</span>
              <span className="muted number">#{user.id}</span>
              <input type="radio" name="credit" checked={target?.id === user.id} onChange={() => choose(user)} />
            </label>
          ))}
        </div>
        {credited.length > 0 && (
          <label className="credit-option">
            <span>取消归属</span>
            <span className="muted">{count(credited.length)} 张</span>
            <input type="radio" name="credit" checked={target === null} onChange={() => choose(null)} />
          </label>
        )}
        <p className="muted">请先核对投稿来源。只有投稿人开启公开主页后，访客才能看到归属。</p>
        <div className="dialog-foot">
          {replaced > 0 && (
            <label className="credit-confirm">
              <input type="checkbox" checked={confirmed} onChange={(event) => setConfirmed(event.target.checked)} />
              确认替换 {count(replaced)} 张图片原有的投稿人
            </label>
          )}
          <PressButton className="button" disabled={!changed.length || (!!replaced && !confirmed)} onPress={save}>
            {buttonText()}
          </PressButton>
        </div>
      </div>
    </Dialog>
  );
}
