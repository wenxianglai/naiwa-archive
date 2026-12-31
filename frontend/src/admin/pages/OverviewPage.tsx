// 概览：等审核的图片、近 14 天的图表、馆里现在、最受欢迎和最近变动。
import { Link } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { SITE } from '../components/Header';
import { PageData } from '../components/PageData';
import { PreviewSkeleton } from '../components/PageSkeleton';
import type { Overview } from '../data/api';
import { api, imageOf, waitingImageOf } from '../data/api';
import { pendingComments, pendingSubmissions } from '../data/status';
import { DayChart } from '../features/overview/DayChart';
import { useInboxPreview } from '../features/overview/useInboxPreview';
import { codeOf, count, nameOf, timeOf } from '../format';
import { useTitle } from '../hooks';
import { useCollectionMotion } from '../useCollectionMotion';

export function OverviewPage() {
  useTitle('概览');
  const overviewRef = useCollectionMotion('.facts-big > div, .top-row');
  return (
    <PageData read={api.overview} skeleton="overview">
      {(overview) => (
        <main className="page page-overview" ref={overviewRef}>
          <Waiting empty={overview.totals.pictures === 0} />
          <Queues />
          <div className="cols">
            <DayChart days={overview.days} />
            <Facts overview={overview} />
          </div>
          <div className="two">
            <Popular pictures={overview.popular} />
            <Changes changes={overview.changes} />
          </div>
        </main>
      )}
    </PageData>
  );
}

function Queues() {
  const submissions = pendingSubmissions.use();
  const comments = pendingComments.use();
  return (
    <nav className="queues" aria-label="其他待办">
      <Link to="/review/submissions">
        <Icon name="upload" />用户投稿
        {submissions > 0 && <span>{count(submissions)}</span>}
        <Icon name="chevron-right" />
      </Link>
      <Link to="/comments">
        <Icon name="comment" />评论审核
        {comments > 0 && <span>{count(comments)}</span>}
        <Icon name="chevron-right" />
      </Link>
      <Link to="/duplicates"><Icon name="search" />查重 <Icon name="chevron-right" /></Link>
    </nav>
  );
}

function Waiting({ empty }: { empty: boolean }) {
  const stripRef = useCollectionMotion('.strip-item > img');
  const { preview, problem, retry } = useInboxPreview();

  if (preview?.total === 0) {
    return (
      <section className="empty" id="waiting-none" aria-label="待审核">
        <h1 className="title-large">{empty ? '档案馆还是空的' : '没有图片在等审核'}</h1>
        <p id="waiting-folder">新图片放进 {preview.folder} 文件夹，就会出现在这里。</p>
        <Link className="button button-small" to={empty ? '/pictures' : '/review'}>{empty ? '管理图片' : '去审核'}</Link>
      </section>
    );
  }
  return (
    <section id="waiting-some" aria-label="待审核">
      <div className="head">
        <h1 className="title-large" id="waiting-heading">
          {preview ? `${count(preview.total)} 张图片在等你` : '待审核图片'}
        </h1>
        <Link className="button button-small" to="/review">
          去审核 <Icon name="chevron-right" />
        </Link>
      </div>
      {problem ? (
        <div className="head" role="alert">
          <p>{preview ? '未能检查重复图片。' : ''}{problem}</p>
          <button className="button button-small" type="button" onClick={retry}>重试</button>
        </div>
      ) : !preview && <PreviewSkeleton />}
      {preview && <div className="strip" id="waiting-strip" ref={stripRef}>
        {preview.pictures.map((entry) => (
          <Link
            className="strip-item"
            key={entry.digest}
            to={`/review/${entry.digest}`}
            aria-label={`审核 ${entry.name}${entry.similar ? '，可能重复' : ''}`}
          >
            <img src={waitingImageOf(entry.digest)} alt="" loading="lazy" />
            {entry.similar != null && <span className="badge-overlay">可能重复</span>}
          </Link>
        ))}
      </div>}
    </section>
  );
}

function Facts({ overview: { totals, days, users_this_month } }: { overview: Overview }) {
  const today = days.at(-1)!;
  const facts = [
    { key: 'pictures', name: '图片', total: totals.pictures, added: today.pictures, when: '今天' },
    { key: 'likes', name: '点赞', total: totals.likes, added: today.likes, when: '今天' },
    { key: 'users', name: '用户', total: totals.users, added: users_this_month, when: '本月' },
  ] as const;

  return (
    <section aria-label="馆里现在">
      <div className="head">
        <h2 className="title">馆里现在</h2>
        <Link className="muted" to="/pictures">管理图片 <Icon name="chevron-right" /></Link>
      </div>
      <dl className="facts-big">
        {facts.map(({ key, name, total, added, when }) => {
          const highest = Math.max(1, ...days.map((day) => day[key]));
          return (
            <div key={name}>
              <dt>{name}</dt>
              <dd>
                <span className="spark" aria-hidden="true">
                  {days.map((day) => <i key={day.date} style={{ height: `${day[key] * 100 / highest}%` }} />)}
                </span>
                <b>{count(total)}</b>
                <span>{when} +{count(added)}</span>
              </dd>
            </div>
          );
        })}
      </dl>
    </section>
  );
}

function Popular({ pictures }: { pictures: Overview['popular'] }) {
  return (
    <section aria-label="最受欢迎">
      <div className="head">
        <h2 className="title">最受欢迎</h2>
        <a className="muted" href={SITE + 'ranking'}>看排行 ↗</a>
      </div>
      {pictures.length === 0 ? (
        <p className="muted">还没有图片</p>
      ) : (
        <ol className="popular" id="popular">
          {pictures.map(({ id, name, digest, likes }, index) => (
            <li key={id}>
              <Link to={`/pictures/${codeOf(id)}`}>
                <span className="top-rank number">{index + 1}</span>
                <img src={imageOf(id, index === 0 ? 640 : 320, digest)} alt={nameOf({ id, name })} loading="lazy" />
                <span className="likes number"><Icon name="heart-filled" />{count(likes)} 赞</span>
              </Link>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}

function Changes({ changes }: { changes: Overview['changes'] }) {
  return (
    <section aria-label="最近变动">
      <div className="head"><h2 className="title">最近变动</h2></div>
      {changes.length === 0 ? (
        <p className="muted">还没有变动</p>
      ) : (
        <ul className="top-list" id="changes">
          {changes.map(({ id, name, action, at }) => (
            <li key={`${id} ${action}`}>
              <Link className="top-row" to={`/pictures/${codeOf(id)}`}>
                <span className="change-image" data-action={action}>
                  <img src={imageOf(id)} alt="" loading="lazy" />
                  <Icon name={action === 'added' ? 'plus' : 'close'} />
                </span>
                <span className="top-text">
                  <span className="muted">{action === 'added' ? '收录了' : '下架了'}</span> <b>{nameOf({ id, name })}</b>
                </span>
                <span className="number muted">{timeOf(at)}</span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
