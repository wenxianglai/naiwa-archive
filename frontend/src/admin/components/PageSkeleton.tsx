import { Bone, LoadingStatus } from '../../components/Skeleton';
import { Icon } from '../../components/Icon';
import { PAGE_SIZE } from '../features/review/desk';
import { CALLS } from '../features/server/calls';
import '../styles/skeleton.css';

function Caption({ index = 0 }: { index?: number }) {
  return (
    <div className="sk-caption">
      <Bone width={[84, 104, 72, 96][index % 4]} />
      <Bone width={index % 2 ? 50 : 62} height={10} />
    </div>
  );
}

function Chips() {
  return (
    <div className="chips sk-chips">
      {Array.from({ length: 8 }, (_, i) => (
        <div key={i}>
          <Bone width={36} height={36} />
          <Bone width={[62, 84, 50][i % 3]} />
        </div>
      ))}
    </div>
  );
}

function Chart({ days }: { days: number }) {
  return (
    <div>
      <div className="head chart-head"><Bone width={220} height={44} /></div>
      <div className="sk-bars">
        {Array.from({ length: days }, (_, i) => (
          <span key={i} style={{ height: [45, 28, 56, 70, 42, 88, 62, 38, 76, 55, 33][i % 11] + '%' }} />
        ))}
      </div>
    </div>
  );
}

function List({ count, avatars = false }: { count: number; avatars?: boolean }) {
  return Array.from({ length: count }, (_, i) => (
    <div key={i} className="sk-item">
      <Bone width={48} height={48} radius={avatars ? 24 : 12} />
      <Caption index={i} />
      <Bone width={42} />
    </div>
  ));
}

function Overview() {
  return (
    <>
      <div className="queues">{[1, 2, 3].map((i) => <Bone height={64} radius={0} key={i} />)}</div>
      <div className="waiting-banner">
        <div className="waiting-copy"><Bone width={132} height={48} /><Bone width={108} height={40} /></div>
      </div>
      <div className="overview-facts">
        <div className="head">
          <h2 className="title">图库统计</h2>
          <Bone width={76} height={38} radius={24} />
        </div>
        <dl className="facts-big">
          {['图片', '点赞', '用户'].map((label) => (
            <div key={label}>
              <dt>{label}</dt>
              <dd>
                <span className="spark"><Bone width={82} height={20} /></span>
                <b><Bone width={54} height={24} /></b>
                <span><Bone width={48} /></span>
              </dd>
            </div>
          ))}
        </dl>
      </div>
      <div className="overview-activity">
        <h2 className="title">趋势</h2>
        <Chart days={14} />
      </div>
      <div className="overview-popular">
        <div className="head">
          <h2 className="title">最受欢迎</h2>
          <Bone width={62} height={38} radius={24} />
        </div>
        <ol className="popular" aria-hidden="true">
          {Array.from({ length: 5 }, (_, index) => (
            <li key={index}><Bone radius={20} /></li>
          ))}
        </ol>
      </div>
      <div className="overview-changes">
        <div className="head"><h2 className="title">最近变动</h2></div>
        <List count={5} />
      </div>
    </>
  );
}

function Thumbnails() {
  return Array.from({ length: Math.min(PAGE_SIZE, 9) }, (_, i) => (
    <span className="queue-tile" key={i} />
  ));
}

export function ReviewFocusSkeleton() {
  return (
    <div className="review-focus">
      <div className="sk-stage" />
      <div className="queue-labels">
        {[1, 2, 3].map((i) => <Bone key={i} height={66} radius={16} />)}
      </div>
      <div className="sk-actions"><Bone height={48} /><Bone height={48} /></div>
    </div>
  );
}

function Review() {
  return (
    <>
      <div className="tools">
        <SkeletonTabs labels={['待审核', '已通过', '已退回']} counts />
        <div className="review-search"><Bone height={44} radius={22} /></div>
        <div className="intake-buttons" aria-hidden="true">
          {[60, 24, 84, 48].map((width) => (
            <div className="intake-action" key={width}>
              <span className="intake-icon"><Bone width={16} height={16} radius={4} /></span>
              <Bone width={width} />
            </div>
          ))}
        </div>
      </div>
      <div className="desk">
        <div className="queue-column">
          <Bone width={124} />
          <div className="queue-scroll">
            <div className="queue"><Thumbnails /></div>
          </div>
        </div>
        <ReviewFocusSkeleton />
      </div>
    </>
  );
}

function Submissions() {
  return (
    <>
      <div className="submissions-heading"><h1 className="title-large">用户投稿</h1><Bone width={72} height={36} /></div>
      <div className="submission-desk">
        <nav><Thumbnails /></nav>
        <ReviewFocusSkeleton />
      </div>
    </>
  );
}

export function SkeletonTabs({ labels, active = 0, counts = false }: {
  labels: string[];
  active?: number;
  counts?: boolean;
}) {
  return (
    <div className="tabs" inert>
      {labels.map((label, i) => (
        <span key={label} className="sk-tab" data-active={active === i}>
          {label}{counts && <span className="badge" />}
        </span>
      ))}
    </div>
  );
}

function ImageGrid() {
  return Array.from({ length: 21 }, (_, i) => (
    <li key={i}>
      <div className="sk-tile-image" />
      <Bone width={i % 2 ? '48%' : '68%'} />
    </li>
  ));
}

function BatchReview() {
  return (
    <div className="batch-workspace page-review">
      <div className="queue-column">
        <div className="batch-options">
          <Bone width="100%" height={32} />
          <Bone width="100%" height={40} />
          <Bone width="100%" height={32} />
          <Bone width={90} height={24} />
        </div>
        <div className="queue-scroll"><div className="queue batch-grid"><Thumbnails /></div></div>
      </div>
      <div className="batch-focus">
        <div className="sk-stage" />
        <Bone height={48} radius={16} />
        <div className="batch-actions"><Bone width={80} /><div className="batch-buttons"><Bone width={140} height={48} /></div></div>
      </div>
    </div>
  );
}

function Pictures() {
  return (
    <>
      <div className="tools">
        <h1 className="title-large">图片</h1>
        <SkeletonTabs labels={['全部', '展示中', '已下架']} counts />
        <Bone width={280} height={44} /><Bone width={110} height={44} />
      </div>
      <Chips />
      <div className="picture-browser">
        <div className="picture-wall">
          <div className="wall-bar"><Bone width={92} /></div>
          <ul><ImageGrid /></ul>
        </div>
        <div className="edit-layout">
          <Bone height={280} radius={20} />
          <div className="sk-fields">
            <Bone width={100} />
            {[1, 2, 3].map((i) => <Bone key={i} height={48} radius={16} />)}
          </div>
        </div>
      </div>
    </>
  );
}

function Users({ avatars = false }: { avatars?: boolean }) {
  return (
    <>
      <div className="tools">
        <h1 className="title-large">用户</h1>
        <SkeletonTabs labels={['用户', '官方头像']} active={avatars ? 1 : 0} counts />
        {avatars ? <Bone width={112} height={38} /> : (
          <div className="search"><Icon name="search" /><Bone width={118} /></div>
        )}
      </div>
      {avatars ? (
        <div className="avatar-grid">
          {Array.from({ length: 21 }, (_, i) => (
            <div key={i} className="avatar-card">
              <Bone width={72} height={72} /><Bone width={68} /><Bone width={90} height={36} />
            </div>
          ))}
        </div>
      ) : (
        <div className="user-browser">
          <div>
            <div className="user-head"><span>用户</span><span>点赞</span><span>加入时间</span><span>上次登录</span></div>
            {Array.from({ length: 12 }, (_, i) => (
              <div key={i} className="user-row">
                <div className="identity"><Bone width={44} height={44} /><Bone width={96} /></div>
                {[30, 86, 100].map((width) => <Bone key={width} width={width} />)}
              </div>
            ))}
          </div>
          <div className="user-details"><Bone width={72} height={72} /><List count={3} /></div>
        </div>
      )}
    </>
  );
}

function Categories({ tags = false }: { tags?: boolean }) {
  return (
    <div className="split">
      <div>
        <div className="head"><h1 className="title">{tags ? '趋势' : '合集'}</h1><Bone width={104} height={44} /></div>
        <div className="tools"><Bone width="74%" height={48} radius={16} /><Bone width={96} height={44} /></div>
        {tags ? <List count={10} /> : (
          <div className="category-list">
            {Array.from({ length: 10 }, (_, i) => (
              <div key={i} className="category-row"><div className="trio" /><Caption index={i} /></div>
            ))}
          </div>
        )}
      </div>
      <div className="edit-form">
        <div className="field"><span className="label">名称</span><Bone height={48} radius={16} /></div>
        <div>
          <span className="label">封面</span>
          <div className="covers">{(tags ? [0] : [0, 1, 2]).map((i) => <span key={i} />)}</div>
        </div>
        <div className="category-usage"><Bone width={148} /><Bone width={88} /></div>
        <div className="form-actions">
          <Bone width={118} />
          <div className="button-pair"><Bone width={82} height={44} /><Bone width={82} height={44} /></div>
        </div>
      </div>
    </div>
  );
}

function Activity() {
  return (
    <>
      <div className="people">
        {Array.from({ length: 14 }, (_, i) => (
          <div key={i}><Bone width={56} height={56} /><Bone width={i % 2 ? 62 : 48} /></div>
        ))}
      </div>
      <div className="top"><Bone width={90} height={24} /><Bone width={206} height={48} /></div>
      <div className="cols">
        <Chart days={30} />
        <div><Bone width={78} height={20} /><List count={5} avatars /></div>
      </div>
      <div className="sk-matrix">{Array.from({ length: 120 }, (_, i) => <span key={i} />)}</div>
    </>
  );
}

function Server() {
  return (
    <>
      <div className="top"><h1 className="title-large">服务器</h1><Bone width={104} /><span className="when" /><Bone width={112} height={44} /></div>
      <section>
        <h2 className="title">接口</h2>
        <div className="cols">
          <div>
            {['图片', '点赞', '账号'].map((group) => (
              <div className="group" key={group}>
                <h3>{group}</h3>
                <div className="tiles">
                  {CALLS.filter((call) => call.group === group).map((call, i) => (
                    <div key={call.id} className="tile"><Caption index={i} /><Bone width={18} height={18} /></div>
                  ))}
                </div>
              </div>
            ))}
          </div>
          <div className="sk-fields">
            <Caption />
            <div className="sk-actions"><Bone height={36} /><Bone height={36} /><Bone height={36} /></div>
            <Bone height={66} radius={12} />
            <div className="sk-gallery">{Array.from({ length: 8 }, (_, i) => <span key={i} />)}</div>
          </div>
        </div>
      </section>
    </>
  );
}

const layouts = {
  overview: Overview,
  'batch-review': BatchReview,
  review: Review,
  submissions: Submissions,
  pictures: Pictures,
  categories: Categories,
  trends: () => <Categories tags />,
  users: Users,
  avatars: () => <Users avatars />,
  activity: Activity,
  server: Server,
};

export type SkeletonPage = keyof typeof layouts;

const scopes: Partial<Record<SkeletonPage, string>> = {
  trends: 'categories',
  avatars: 'users',
};

export function PageSkeleton({ page }: { page: SkeletonPage }) {
  const Layout = layouts[page];
  const scope = scopes[page] ?? page;
  return (
    <div className="page admin-wait">
      <LoadingStatus>正在读图库…</LoadingStatus>
      <div className={`skeleton page-${scope}`} data-kind={page === 'trends' ? 'tag' : undefined} aria-hidden="true">
        <Layout />
      </div>
    </div>
  );
}
