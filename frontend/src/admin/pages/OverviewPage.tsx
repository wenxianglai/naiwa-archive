// 概览：等审核的图片、近 14 天的图表、馆里现在、最受欢迎和最近变动。
import { Link } from 'react-router-dom';
import { PageData } from '../components/PageData';
import { PreviewSkeleton } from '../components/PageSkeleton';
import type { Overview } from '../data/api';
import { api, imageOf, waitingImageOf } from '../data/api';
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
          <section aria-label="在架图库">
            <div className="head">
              <h1 className="title-large">{count(overview.totals.pictures)} 张图片在展示</h1>
              <Link className="button button-small" to="/pictures">管理图片</Link>
            </div>
            <div className="gallery-preview">
              {overview.popular.map(({ id, name, digest }) => (
                <Link key={id} to={`/pictures/${codeOf(id)}`}>
                  <img src={imageOf(id, 320, digest)} alt="" />
                  <span>{nameOf({ id, name })}</span>
                </Link>
              ))}
            </div>
          </section>
          <Waiting />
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

function Waiting() {
  const stripRef = useCollectionMotion('.strip-item > img');
  const { preview, problem, retry } = useInboxPreview();

  if (preview?.total === 0) {
    return (
      <section className="empty" id="waiting-none" aria-label="待审核">
        <h2 className="title">没有图片在等审核</h2>
        <p id="waiting-folder">新图片放进 {preview.folder} 文件夹，就会出现在这里。</p>
      </section>
    );
  }
  return (
    <section id="waiting-some" aria-label="待审核">
      <div className="head">
        <h2 className="title" id="waiting-heading">
          {preview ? `${count(preview.total)} 张图片在等审核` : '待审核图片'}
        </h2>
        <Link className="button button-small" to="/review">
          去审核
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
    { name: '图片', total: totals.pictures, added: today.pictures, when: '今天' },
    { name: '点赞', total: totals.likes, added: today.likes, when: '今天' },
    { name: '用户', total: totals.users, added: users_this_month, when: '本月' },
  ];

  return (
    <section aria-label="馆里现在">
      <h2 className="title">馆里现在</h2>
      <dl className="facts-big">
        {facts.map(({ name, total, added, when }) => (
          <div key={name}>
            <dt>{name}</dt>
            <dd>
              <b>{count(total)}</b>
              {added > 0 && (
                <span>
                  {when} +{count(added)}
                </span>
              )}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

function Popular({ pictures }: { pictures: Overview['popular'] }) {
  return (
    <section aria-label="最受欢迎">
      <h2 className="title">最受欢迎</h2>
      {pictures.length === 0 ? (
        <p className="muted">还没有图片</p>
      ) : (
        <ol className="top-list" id="popular">
          {pictures.map(({ id, name, digest, likes }, index) => (
            <li key={id}>
              <Link className="top-row" to={`/pictures/${codeOf(id)}`}>
                <span className="top-rank number">{index + 1}</span>
                <img src={imageOf(id, 320, digest)} alt="" loading="lazy" />
                <span className="top-text">
                  <b>{nameOf({ id, name })}</b>
                </span>
                <span className="number muted">{count(likes)} 点赞</span>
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
      <h2 className="title">最近变动</h2>
      {changes.length === 0 ? (
        <p className="muted">还没有变动</p>
      ) : (
        <ul className="top-list" id="changes">
          {changes.map(({ id, name, action, at }) => (
            <li key={`${id} ${action}`}>
              <Link className="top-row" to={`/pictures/${codeOf(id)}`}>
                <img src={imageOf(id)} alt="" loading="lazy" />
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
