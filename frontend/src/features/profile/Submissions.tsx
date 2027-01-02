import { useEffect, useRef, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { ApiError, type Profile, type SubmissionHistory } from '../../../naiwa';
import { Icon } from '../../components/Icon';
import { api, explain } from '../../data/api';
import { codeOf } from '../../data/pictures';
import { HistorySkeleton } from './HistorySkeleton';

const status = { pending: '待审核', accepted: '已收录', rejected: '已退回' };

export function Submissions({ profile }: { profile: Profile }) {
  const [params] = useSearchParams();
  const id = Number(params.get('submission'));
  const focus = Number.isSafeInteger(id) && id > 0 ? id : undefined;
  const located = useRef(false);
  const input = useRef<HTMLInputElement>(null);
  const [file, setFile] = useState<File>();
  const [url, setUrl] = useState('');
  const [history, setHistory] = useState<SubmissionHistory>();
  const [problem, setProblem] = useState('');
  const [notice, setNotice] = useState('');
  const [loading, setLoading] = useState(true);
  const [sending, setSending] = useState(false);
  const [error, setError] = useState('');
  const round = useRef(0);

  useEffect(() => {
    if (!file) return;
    const preview = URL.createObjectURL(file);
    setUrl(preview);
    return () => URL.revokeObjectURL(preview);
  }, [file]);

  async function refresh(before?: number) {
    const key = ++round.current;
    setLoading(true);
    setError('');
    try {
      const next = await api.submissions(before, focus);
      if (key !== round.current) return;
      setHistory((old) => before && old ? { ...next, data: [...old.data, ...next.data] } : next);
    } catch (err) {
      if (key === round.current) setError(explain(err));
    } finally {
      if (key === round.current) setLoading(false);
    }
  }

  useEffect(() => {
    void refresh();
    return () => {
      round.current++;
    };
  }, []);

  useEffect(() => {
    if (!focus || !history || located.current) return;
    const target = document.getElementById(`submission-${focus}`) ?? document.getElementById('submission-missing');
    if (!target) return;
    located.current = true;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: 'center', behavior: 'instant' });
  }, [focus, history]);

  useEffect(() => {
    if (sending || loading || !history?.data.some((row) => row.status === 'pending')) return;
    const update = () => {
      if (!document.hidden) void refresh();
    };
    document.addEventListener('visibilitychange', update);
    return () => document.removeEventListener('visibilitychange', update);
  }, [history, loading, sending]);

  function choose(next?: File) {
    setProblem('');
    setNotice('');
    setFile(undefined);
    setUrl('');
    if (!next) return;
    if (next.size > 5 * 1024 * 1024) return setProblem('图片不能超过 5 MB。');
    if (next.type && !['image/jpeg', 'image/png'].includes(next.type)) return setProblem('请选择 JPEG 或 PNG 图片。');
    setFile(next);
  }

  async function submit() {
    if (!file || sending) return;
    setSending(true);
    setProblem('');
    try {
      const row = await api.submitPicture(file);
      choose();
      setNotice(`投稿 #${row.id} 已提交，审核结果会在「消息通知」和下方记录中显示。`);
      await refresh();
    } catch (err) {
      setProblem(err instanceof ApiError && [409, 413, 422, 429].includes(err.status) ? err.message : explain(err));
    } finally {
      setSending(false);
    }
  }

  return (
    <div className="submission-page">
      <Link className="public-link label-lg" to="/profile">返回个人主页</Link>
      <h1 className="headline-lg">我的投稿</h1>
      <section className="submission-picker" aria-label="投稿图片">
        {file && url ? <img src={url} alt="所选图片预览" /> : <Icon name="upload" />}
        <div>
          <h2 className="title-md">{file ? file.name : '分享一张奶蛙图片'}</h2>
          <p className="body-md">静态 JPEG 或 PNG，单张不超过 5 MB。请只提交有权分享的图片。</p>
        </div>
        <input ref={input} type="file" hidden accept="image/jpeg,image/png" onChange={(event) => {
          const selected = event.target.files?.[0];
          event.target.value = '';
          if (selected) choose(selected);
        }} />
        <div className="member-actions">
          <button type="button" className={file ? 'label-lg' : 'button label-lg'} disabled={sending}
            onClick={() => input.current?.click()}>{file ? '重新选择' : '选择图片'}</button>
          {file && <button type="button" className="button label-lg" disabled={sending} onClick={submit}>
            {sending ? '正在提交…' : '提交审核'}
          </button>}
        </div>
        {problem && <p role="alert" className="notice-text">{problem}</p>}
        {notice && <p role="status">{notice}</p>}
      </section>
      <p className="submission-hint body-md">
        审核通过后，图片会进入公开图库。
        {profile.profile_public
          ? <Link to={`/user/${profile.id}?tab=post`}>在公开主页查看已收录投稿</Link>
          : '你的主页尚未公开，访客看不到投稿人。可在「编辑资料」中开启公开主页。'}
      </p>
      <section aria-label="投稿记录">
        <div className="submission-heading">
          <h2 className="headline-md">投稿记录</h2>
          <button type="button" className="label-lg" disabled={loading || sending} onClick={() => refresh()}>
            {loading ? '读取中…' : '刷新'}
          </button>
        </div>
        {error && <p role="alert">{error}</p>}
        {!history && loading && <HistorySkeleton messages={false} />}
        {focus && history && !history.data.some((row) => row.id === focus) && (
          <p id="submission-missing" tabIndex={-1}>这条投稿记录不存在或暂不可见。</p>
        )}
        {history?.data.length === 0 && <p className="body-md">还没有投稿，提交后可在这里查看进度。</p>}
        {history?.data.map((row) => {
          const code = row.meme_id && codeOf(row.meme_id);
          const image = row.meme_id ? api.image(row.meme_id, 320) : row.thumbnail;
          return (
            <article className="submission-row" key={row.id} id={`submission-${row.id}`}
              data-located={row.id === focus || undefined} tabIndex={row.id === focus ? -1 : undefined}>
              {image ? <img src={image} alt="" loading="lazy" /> : <span className="submission-stub"><Icon name="upload" /></span>}
              <div>
                {code ? <Link className="title-md" to={`/picture/${code}`}>{row.name || code}</Link> :
                  <strong>投稿 #{row.id}</strong>}
                <p className="body-md">{new Date(row.created_at).toLocaleString('zh-CN')}</p>
                {row.reason && <p className="body-md">退回原因 · {row.reason}</p>}
                {row.status === 'accepted' && !code && <p className="body-md">当前不可查看</p>}
              </div>
              <span className="label-md">{status[row.status]}</span>
            </article>
          );
        })}
        {history?.next_before && <button type="button" className="public-link label-lg" disabled={loading || sending}
          onClick={() => refresh(history.next_before!)}>加载更多</button>}
      </section>
    </div>
  );
}
