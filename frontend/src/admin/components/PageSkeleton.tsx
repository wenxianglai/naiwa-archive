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

function Chips({ count = 8 }: { count?: number }) {
  return (
    <div className="chips sk-chips">
      {Array.from({ length: count }, (_, i) => (
        <div key={i}>
          <Bone width={36} height={36} />
          <Bone width={[62, 84, 50][i % 3]} />
        </div>
      ))}
    </div>
  );
}

function Preview() {
  return (
    <div className="strip sk-preview">
      {Array.from({ length: 8 }, (_, i) => <span className="strip-item" key={i} />)}
    </div>
  );
}

export function PreviewSkeleton() {
  return (
    <>
      <LoadingStatus>正在读取待审核图片…</LoadingStatus>
      <div className="skeleton" aria-hidden="true"><Preview /></div>
    </>
  );
}

function Chart({ days }: { days: number }) {
  return (
    <div>
      <div className="tools"><Bone width={108} height={22} /><Bone width={168} height={44} /></div>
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
      <div className="head"><Bone width={172} height={24} /><Bone width={96} height={44} /></div>
      <Preview />
      <div className="cols">
        <Chart days={14} />
        <div>
          <h2 className="title">馆里现在</h2>
          {['图片', '点赞', '用户'].map((label) => (
            <div className="sk-item" key={label}>{label}<Bone width={82} height={28} /><Bone width={54} /></div>
          ))}
        </div>
      </div>
      <div className="two">
        <div><h2 className="title">最受欢迎</h2><List count={6} /></div>
        <div><h2 className="title">最近变动</h2><List count={6} /></div>
      </div>
    </>
  );
}

export function ReviewDeskSkeleton() {
  return (
    <div className="desk">
      <div className="queue-column">
        <div className="queue">
          {Array.from({ length: Math.min(PAGE_SIZE, 9) }, (_, i) => (
            <div className="q row-button" key={i}>
              <Bone width={56} height={56} radius={12} />
              <Caption index={i} />
            </div>
          ))}
        </div>
      </div>
      <div className="stage" />
      <div className="sk-fields">
        <span>名称</span><Bone height={48} radius={14} />
        <span>标签</span>
        <div className="sk-actions">{[52, 72, 56, 68].map((w) => <Bone key={w} width={w} height={36} />)}</div>
        <Caption />
        <div className="sk-actions"><Bone height={48} /><Bone height={48} /></div>
      </div>
    </div>
  );
}

function Review() {
  return (
    <>
      <div className="tools">
        <Bone width={342} height={48} />
        <Bone width={302} height={44} />
        <div className="sk-actions"><Bone width={88} height={44} /><Bone width={104} height={44} /></div>
      </div>
      <ReviewDeskSkeleton />
    </>
  );
}

function Submissions() {
  return (
    <>
      <div className="tools"><Bone width={80} /><h1 className="title-large">用户投稿</h1><Bone width={92} height={44} /></div>
      <div className="submission-desk">
        <nav><List count={9} /></nav>
        <figure><div className="sk-submission" /></figure>
        <div className="submission-editor">
          <Caption />
          <Bone height={48} radius={16} />
          <Bone height={48} radius={16} />
          <Bone height={48} radius={16} />
          <div className="button-pair"><Bone height={48} /><Bone height={48} /></div>
        </div>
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

function BatchReview() {
  return (
    <>
      <div className="tools">
        <h1 className="title">标签</h1>
        <p><Bone width={428} /></p>
      </div>
      <div className="review-filters">
        <div className="review-progress">
          <Bone width={88} /><Bone width={140} height={8} />
          {[80, 50, 76, 88].map((w) => <Bone key={w} width={w} />)}
        </div>
        {[116, 230, 138, 144].map((w) => <Bone key={w} width={w} height={36} />)}
        <Bone width={72} />
      </div>
      <div className="batch-controls" data-expanded="false">
        <div className="batch-expand"><Bone width={132} height={36} /></div>
        <div className="batch-mode">
          <SkeletonTabs labels={['追加', '移除', '替换全部']} />
          <div className="search"><Icon name="search" /><Bone width={96} /></div>
        </div>
        <div className="label-editor">
          {['标签', '合集'].map((label) => (
            <div key={label}>
              <div className="sk-actions">{label}<Bone width={120} height={36} /></div>
              <div className="sk-picks">
                {[126, 66, 82, 130, 58, 110, 152, 68, 142, 94, 86, 124].map((w) => (
                  <Bone key={w} width={w} height={36} />
                ))}
              </div>
            </div>
          ))}
        </div>
        <div className="batch-actions">
          <span className="title-small">待审核</span>
          <Bone width={58} height={36} /><Bone width={84} height={36} /><Bone width={58} height={36} />
          <span className="selection-count"><Bone width={56} /></span>
          <Bone width={110} height={38} /><Bone width={110} height={38} /><Bone width={110} height={38} />
        </div>
      </div>
      <div className="batch-grid">
        {Array.from({ length: 21 }, (_, i) => (
          <div key={i} className="batch-tile">
            <div className="sk-tile-image" />
            <div className="tile-name"><Bone width={i % 2 ? '48%' : '36%'} /></div>
            <Bone width="68%" height={10} />
            <Bone width={i % 3 ? '88%' : '58%'} height={10} />
          </div>
        ))}
      </div>
    </>
  );
}

function Table({ pictures = false, avatars = false }: { pictures?: boolean; avatars?: boolean }) {
  const columns = pictures ? ['', '图片', '合集', '点赞', '收录时间', '状态'] : ['用户', '点赞', '加入时间', '上次登录'];
  const size = pictures ? 56 : 44;
  return (
    <>
      {pictures && <Chips />}
      <div className="tools">
        {pictures ? (
          <div className="filters">
            <Bone width={360} height={44} />
            <Bone width={88} height={44} />
            <Bone width={104} height={44} />
          </div>
        ) : (
          <>
            <SkeletonTabs labels={['用户', '官方头像']} active={avatars ? 1 : 0} counts />
            {avatars ? <Bone width={112} height={38} /> : (
              <div className="search"><Icon name="search" /><Bone width={118} /></div>
            )}
          </>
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
        <table className={pictures ? 'table pictures' : 'table users'}>
          <thead><tr>{columns.map((name) => <th key={name}>{name}</th>)}</tr></thead>
          <tbody>
            {Array.from({ length: 14 }, (_, i) => (
              <tr key={i}>
                {pictures && <td><Bone width={18} height={18} radius={5} /></td>}
                <th>
                  <div className="row-button">
                    <Bone width={size} height={size} radius={pictures ? 12 : 24} />
                    <Caption index={i} />
                  </div>
                </th>
                {(pictures ? [62, 30, 90, 44] : [30, 86, 120]).map((w) => <td key={w}><Bone width={w} /></td>)}
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </>
  );
}

function PictureEditor() {
  return (
    <div className="sk-editor">
      <div className="dialog-head"><h2><Bone width={104} height={16} /></h2></div>
      <div className="edit-layout">
        <div className="edit-picture">
          <div className="shot"><span className="sk" /></div>
          <div className="sk-actions"><Bone width={86} height={36} /><Bone width={96} height={36} /></div>
        </div>
        <div className="edit-side">
          <Bone width={40} /><Bone height={48} radius={14} />
          {['标签', '合集'].map((label) => (
            <div className="sk-fields" key={label}>
              {label}
              <div className="sk-actions"><Bone height={36} /><Bone height={36} /><Bone height={36} /></div>
            </div>
          ))}
          <Bone width="60%" />
          <dl className="facts">
            {['收录时间', '点赞', '尺寸', '大小'].map((name, i) => (
              <div key={name} className="sk-fact"><dt>{name}</dt><dd><Bone width={[84, 32, 74, 54][i]} /></dd></div>
            ))}
          </dl>
          <div className="button-pair"><Bone height={48} /><Bone height={48} /></div>
        </div>
      </div>
    </div>
  );
}

function Categories({ tags = false }: { tags?: boolean }) {
  return (
    <div className="split">
      <div>
        <div className="head"><h1 className="title">{tags ? '趋势' : '合集'}</h1><Bone width={104} height={44} /></div>
        <div className="tools"><Bone width="74%" height={48} radius={16} /><Bone width={96} height={44} /></div>
        {tags ? <Chips count={24} /> : Array.from({ length: 10 }, (_, i) => (
          <div key={i} className="category-row">
            <div className="trio">{[0, 1, 2].map((j) => <Bone key={j} height={60} radius={0} />)}</div>
            <Caption index={i} />
          </div>
        ))}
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
  pictures: () => <Table pictures />,
  'picture-editor': PictureEditor,
  categories: Categories,
  trends: () => <Categories tags />,
  users: Table,
  avatars: () => <Table avatars />,
  activity: Activity,
  server: Server,
};

export type SkeletonPage = keyof typeof layouts;

const scopes: Partial<Record<SkeletonPage, string>> = {
  trends: 'categories',
  avatars: 'users',
  'picture-editor': 'pictures',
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
