// 概览：等审核的图片、近 14 天的图表、图库统计、最受欢迎和最近变动。
import { type CSSProperties, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { LoadingStatus } from '../../components/Skeleton';
import { SITE } from '../components/Header';
import { NavIcon, type NavIconName } from '../components/NavIcon';
import { PageData } from '../components/PageData';
import type { InboxPreview, Overview } from '../data/api';
import { api, imageOf, waitingImageOf } from '../data/api';
import { duplicates, type Pair } from '../data/duplicates';
import { libraryName, pendingDuplicates, pendingComments, pendingSubmissions } from '../data/status';
import { DayChart } from '../features/overview/DayChart';
import { useInboxPreview } from '../features/overview/useInboxPreview';
import { observeThumbnail } from '../features/review/thumbnail';
import { codeOf, count, nameOf } from '../format';
import { useTitle } from '../hooks';
import { useCollectionMotion } from '../useCollectionMotion';

export function OverviewPage() {
  useTitle('概览');
  const overviewRef = useCollectionMotion('.facts-big > div, .top-row');
  return (
    <PageData read={api.overview} skeleton="overview">
      {(overview) => (
        <main className="page page-overview" ref={overviewRef}>
          <Queues />
          <Waiting empty={overview.totals.pictures === 0} />
          <Facts overview={overview} />
          <DayChart days={overview.days} />
          <Popular pictures={overview.popular} />
          <Changes changes={overview.changes} />
        </main>
      )}
    </PageData>
  );
}

function Queues() {
  const submissions = pendingSubmissions.use();
  const comments = pendingComments.use();
  const rawPairs = pendingDuplicates.use();
  const pairs = rawPairs ?? 0;
  const library = libraryName.use();
  const [samples, setSamples] = useState<Pair[]>([]);
  useEffect(() => {
    if (library !== '正式图库') return;
    const controller = new AbortController();
    duplicates.previewPending(controller.signal)
      .then(({ total, items }) => {
        if (!controller.signal.aborted) {
          pendingDuplicates.set(total);
          setSamples(items);
        }
      }).catch(() => {}); // 查重预览不影响其他待办
    return () => controller.abort();
  }, [library]);
  const items: readonly {
    to: string;
    icon: NavIconName;
    label: string;
    pending: number;
    meta: string;
    previews?: readonly Pair[];
  }[] = [
    {
      to: '/review/submissions',
      icon: 'submissions',
      label: '用户投稿',
      pending: submissions,
      meta: submissions > 0 ? `${count(submissions)} 份待审` : '暂无待审',
    },
    {
      to: '/comments',
      icon: 'comments',
      label: '评论审核',
      pending: comments,
      meta: comments > 0 ? `${count(comments)} 条待审` : '暂无待审',
    },
    {
      to: '/duplicates',
      icon: 'duplicates',
      label: '查重',
      pending: pairs,
      meta: pairs > 0
        ? `${count(pairs)} 组待复核`
        : rawPairs === undefined ? '查看候选' : '暂无待复核',
      previews: samples,
    },
  ];
  return (
    <nav className="queues" aria-label="待办入口">
      {items.map((item) => (
        <Link key={item.to} to={item.to} data-pending={item.pending > 0 || undefined}>
          <span className="queue-icon" aria-hidden="true">
            <NavIcon name={item.icon} />
          </span>
          <span className="queue-copy">
            <strong className="queue-title">{item.label}</strong>
            <small className="queue-meta number">{item.meta}</small>
          </span>
          {item.previews && item.previews.length > 0 && (
            <span className="queue-previews" aria-hidden="true">
              {item.previews.flatMap(({ id, a, b }) => [a, b].map((pic) => (
                <img key={`${id}-${pic.id}`} src={imageOf(pic.id, 320, pic.digest)} alt="" />
              )))}
            </span>
          )}
          {item.pending > 0 && <span className="queue-count number">{count(item.pending)}</span>}
          <Icon name="chevron-right" className="icon queue-arrow" />
        </Link>
      ))}
    </nav>
  );
}

function WaitingPhotos({ pictures }: Pick<InboxPreview, 'pictures'>) {
  const strip = useRef<HTMLDivElement>(null);
  const [wide, setWide] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);

  useLayoutEffect(() => {
    const element = strip.current!;
    const measure = () => setWide(element.clientWidth > 640);
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, []);

  const primary = pictures.slice(0, 8);
  const extra = wide ? pictures.slice(8) : [];
  const ordered = [...extra, ...primary];
  const primaryMiddle = (primary.length - 1) / 2;
  const active = ordered.findIndex(({ digest }) => digest === selected);
  const open = active < 0 ? extra.length + Math.floor(primaryMiddle) : active;

  return (
    <div ref={strip} className="waiting-photos" id="waiting-strip" data-extended={extra.length > 0}
      onMouseLeave={() => setSelected(null)}>
      {ordered.map((entry, index) => {
        const current = index === open;
        return (
          <Link
            key={entry.digest}
            className="strip-item"
            data-open={current}
            style={{
              '--slot': index - extra.length - primaryMiddle,
              '--rise-slot': index - (ordered.length - 1) / 2,
              '--side': Math.sign(index - open),
              zIndex: current ? ordered.length + 1 : ordered.length - index,
            } as CSSProperties}
            to={`/review/${entry.digest}`}
            aria-label={`审核 ${entry.name}${entry.similar != null ? '，可能重复' : ''}`}
            onPointerMove={(event) => {
              if (event.pointerType === 'mouse' && !current) setSelected(entry.digest);
            }}
            onFocus={(event) => {
              if (event.currentTarget.matches(':focus-visible')) setSelected(entry.digest);
            }}
          >
            <img ref={observeThumbnail} data-src={waitingImageOf(entry.digest)} alt="" decoding="async" />
            {entry.similar != null && <span className="badge-overlay"><Icon name="info" /><span>可能重复</span></span>}
          </Link>
        );
      })}
    </div>
  );
}

function Waiting({ empty }: { empty: boolean }) {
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
      <div className="waiting-banner">
        <div className="waiting-copy">
          <h1 id="waiting-heading">
            {preview ? <><strong>{count(preview.total)}</strong> 张图片在等着你审核</> : '待审核图片'}
          </h1>
          <Link className="button button-small section-action" to="/review">去审核</Link>
        </div>
        {preview && <WaitingPhotos pictures={preview.pictures} />}
        {!preview && !problem && <LoadingStatus>正在读取待审核图片…</LoadingStatus>}
      </div>
      {problem && (
        <div className="head" role="alert">
          <p>{preview ? '未能检查重复图片。' : ''}{problem}</p>
          <button className="button button-small" type="button" onClick={retry}>重试</button>
        </div>
      )}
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
    <section className="overview-facts" aria-labelledby="overview-facts-heading">
      <div className="head">
        <h2 className="title" id="overview-facts-heading">图库统计</h2>
        <Link className="button button-small section-action" to="/pictures">管理图片</Link>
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
    <section className="overview-popular" aria-label="最受欢迎">
      <div className="head">
        <h2 className="title">最受欢迎</h2>
        <a className="button button-small section-action" href={SITE + 'ranking'}>看排名</a>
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

const changeTime = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric',
  month: 'long',
  day: 'numeric',
  hour: '2-digit',
  minute: '2-digit',
  hourCycle: 'h23',
});

function Changes({ changes }: { changes: Overview['changes'] }) {
  return (
    <section className="overview-changes" aria-label="最近变动">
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
                <span className="change-copy">
                  <span className="top-text">
                    <span className="muted">{action === 'added' ? '收录了' : '下架了'}</span> <b>{nameOf({ id, name })}</b>
                  </span>
                  <time className="muted" dateTime={at}>{changeTime.format(new Date(at))}</time>
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
