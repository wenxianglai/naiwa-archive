import { useEffect, useRef, useState, type ReactNode } from 'react';
import type { ProfileTab } from '../../naiwa';
import { Link, useLocation, useNavigate, useNavigationType, useParams, useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { ListEnd } from '../components/ListEnd';
import { PictureWall, WallSkeleton } from '../components/PictureWall';
import { Bone } from '../components/Skeleton';
import { Thumbnail } from '../components/Thumbnail';
import { api } from '../data/api';
import { allPictures, usePictures, type PictureItem } from '../data/pictures';
import { useAccount } from '../data/account';
import { publicFace, usePublicProfile } from '../data/publicProfiles';
import { profileActivity, sampleProfiles, type Activity, type SampleProfile } from '../data/samples';
import '../styles/user.css';

// 示例图库共 40 张，单独缓存，避免改变探索页的分页。
const library = { ...allPictures({}, Infinity), key: 'demo profiles' };
const tabs = { feed: '动态', post: '投稿', like: '喜欢' };
const empty = { feed: '还没有动态', post: '还没有投稿', like: '还没有喜欢的奶蛙' };
const actions = {
  post: { icon: 'upload', label: '投稿了' },
  like: { icon: 'heart', label: '点赞了' },
  talk: { icon: 'comment', label: '评论了' },
} as const;

function ActivityRow({ entry }: { entry: Activity }) {
  const { kind, at, replyTo, text, pictures, commentId } = entry;
  const action = actions[kind];
  const label = replyTo ? `回复了 ${replyTo}` : entry.isReply ? '回复了评论' : action.label;
  const content = (
    <>
      <span className="user-icon"><Icon name={action.icon} /></span>
      <div className="user-event-body">
        <div className="user-caption">
          <p>{label}</p>
          <time className="number" dateTime={at}>{entry.time ?? at.replace('T', ' ')}</time>
          {text && <p className="user-quote">{text}</p>}
        </div>
        <div className="user-images">
          {commentId ? (
            <span><Thumbnail loading="lazy" src={api.image(pictures[0].id, 640)} alt={pictures[0].title} /></span>
          ) : pictures.map((picture) => (
            <Link key={picture.id} to={picture.href} aria-label={picture.label}
              style={kind === 'post' ? { aspectRatio: `${picture.width} / ${picture.height}` } : undefined}>
              <Thumbnail loading="lazy" src={api.image(picture.id, 640)} alt={picture.title} />
            </Link>
          ))}
        </div>
      </div>
    </>
  );
  return commentId ? (
    <Link className="user-event" data-kind={kind} to={`${pictures[0].href}?comment=${commentId}`}>
      {content}
    </Link>
  ) : (
    <article className="user-event" data-kind={kind}>{content}</article>
  );
}

function ShareProfile({ address }: { address: string }) {
  const [message, setMessage] = useState('');
  const timer = useRef<number | undefined>(undefined);
  useEffect(() => () => window.clearTimeout(timer.current), []);

  async function share() {
    try {
      await navigator.clipboard.writeText(new URL(address, window.location.origin).href);
      setMessage('已复制');
    } catch {
      setMessage('复制失败');
    }
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => setMessage(''), 1600);
  }

  return (
    <button type="button" className="user-share button label-lg" aria-label="分享主页" onClick={share}>
      <Icon name="share" />
      <span aria-live="polite">{message || <span className="user-share-label">分享主页</span>}</span>
    </button>
  );
}

interface ProfileViewProps {
  person: { name: string; face: string; handle: string; bio: string };
  posts: number;
  likes: number | null;
  received: number;
  ready: boolean;
  tab: ProfileTab;
  children: ReactNode;
}

function ProfileActions({ address }: { address?: string }) {
  const navigate = useNavigate();
  const { state } = useLocation();
  function goBack() {
    if (state?.fromPicture || state?.fromProfile) navigate(-1);
    else navigate('/explore', { replace: true });
  }
  return (
    <div className="user-actions">
      <button type="button" className="user-back button" aria-label="返回" onClick={goBack}>
        <Icon name="chevron-left" />
      </button>
      {address && <ShareProfile address={address} />}
    </div>
  );
}

function ProfileView({ person, posts, likes, received, ready, tab, children }: ProfileViewProps) {
  const { state } = useLocation();
  const address = `/user/${person.handle}`;
  const heading = useRef<HTMLHeadingElement>(null);
  const navigation = useNavigationType();

  useEffect(() => {
    document.title = `奶蛙档案馆 — ${person.name}的主页`;
    if (navigation === 'PUSH') heading.current?.focus({ preventScroll: true });
  }, []);

  return (
    <>
      <ProfileActions address={address} />
      <section className="user-head" aria-label="个人资料">
        <img src={person.face} alt="" />
        <div className="user-name">
          <h1 ref={heading} tabIndex={-1}>{person.name}</h1>
          <span className="body-md">{/^\d+$/.test(person.handle) ? '#' : '@'}{person.handle}</span>
          {person.bio && <p className="body-lg">{person.bio}</p>}
        </div>
        <div className="user-counts number">
          <p><strong>{ready ? posts : '—'}</strong>投稿</p>
          <p><strong>{ready ? received.toLocaleString('zh-CN') : '—'}</strong>获赞</p>
        </div>
      </section>
      <nav className="user-tabs" aria-label="主页内容">
        {Object.entries(tabs).map(([key, label]) => key === 'like' && likes === null ? null : (
          <Link key={key} to={key === 'feed' ? address : `${address}?tab=${key}`} replace state={state}
            aria-current={tab === key ? 'page' : undefined}>
            {label}
            {key !== 'feed' && <span className="number">{ready ? (key === 'post' ? posts : likes) : '—'}</span>}
          </Link>
        ))}
      </nav>
      {children}
    </>
  );
}

function Contents({ tab, face, feed, grid, status }: {
  tab: ProfileTab;
  face: string;
  feed: readonly Activity[];
  grid: readonly PictureItem[];
  status: 'loading' | 'ready' | 'failed';
}) {
  if (!(tab === 'feed' ? feed : grid).length) {
    return (
      <div className="user-empty title-md">
        <img src={face} alt="" />
        <p>{empty[tab]}</p>
      </div>
    );
  }
  return tab === 'feed' ? (
    <section aria-label="动态">
      {feed.map((entry) => <ActivityRow key={entry.commentId ?? entry.kind + entry.at + entry.pictures[0].id} entry={entry} />)}
    </section>
  ) : (
    <PictureWall key={tab} label={tabs[tab]} list={{ pictures: grid, status }} resetKey={tab} />
  );
}

function UserContentsSkeleton({ tab }: { tab: ProfileTab }) {
  if (tab !== 'feed') return <WallSkeleton />;
  return (
    <div className="skeleton user-events-wait" aria-hidden="true">
      {['talk', 'talk', 'like', 'talk', 'like', 'talk'].map((kind, i) => (
        <div key={i} className="user-event" data-kind={kind}>
          <span className="user-icon" />
          <div className="user-event-body">
            <div className="user-caption">
              <Bone width={i % 2 ? 84 : 110} height={14} />
              <Bone width={98} height={10} />
              {kind === 'talk' && <Bone width={i % 2 ? 140 : 176} />}
            </div>
            <div className="user-images">
              {Array.from({ length: kind === 'talk' ? 1 : 4 }, (_, j) => <span key={j} />)}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

function UserSkeleton({ tab }: { tab: ProfileTab }) {
  return (
    <>
      <ProfileActions />
      <div className="user-head skeleton" aria-hidden="true">
        <span className="user-avatar-wait sk" />
        <div className="user-name">
          <Bone width={94} height={20} />
          <Bone width={68} />
          <Bone width={210} />
        </div>
        <div className="user-counts">
          <p><Bone width={30} />投稿</p>
          <p><Bone width={42} />获赞</p>
        </div>
      </div>
      <div className="user-tabs skeleton" aria-hidden="true">
        <Bone width={76} height={40} />
        <Bone width={96} height={40} />
      </div>
      <UserContentsSkeleton tab={tab} />
    </>
  );
}

function DemoProfile({ person, tab }: { person: SampleProfile; tab: ProfileTab }) {
  const { state } = useLocation();
  const list = usePictures(library);
  const { feed, posts, likes } = profileActivity(person, list.pictures, state?.fromPicture);
  const received = posts.reduce((total, picture) => total + picture.likes, 0);
  const ready = list.status === 'ready' || list.pictures.length > 0;
  return (
    <ProfileView person={person} tab={tab} posts={posts.length} likes={likes.length} received={received} ready={ready}>
      {!ready && list.status === 'loading' && <UserContentsSkeleton tab={tab} />}
      {ready && <Contents tab={tab} face={person.face} feed={feed} grid={tab === 'post' ? posts : likes} status={list.status} />}
      <ListEnd list={list} />
    </ProfileView>
  );
}

function MissingProfile() {
  const { state } = useLocation();
  const navigate = useNavigate();
  useEffect(() => { document.title = '奶蛙档案馆 — 主页不可用'; }, []);
  return (
    <div className="user-empty">
      <h1 className="headline-md">{state?.fromComment ? '这位用户的主页未公开' : '主页不存在或内容未公开'}</h1>
      {state?.fromComment ? (
        <button className="button label-lg" type="button" onClick={() => navigate(-1)}>返回评论区</button>
      ) : <Link className="button label-lg" to="/explore">去探索</Link>}
    </div>
  );
}

function PublicProfile({ id, tab }: { id: number; tab: ProfileTab }) {
  const { profile, feed, list, missing } = usePublicProfile(id, tab);
  if (missing) return <MissingProfile />;
  if (!profile) return (
    <>
      {list.status === 'loading' && <UserSkeleton tab={tab} />}
      <ListEnd list={list} />
    </>
  );
  const person = { name: profile.nickname, handle: String(id), face: publicFace(profile), bio: profile.bio };
  return (
    <ProfileView person={person} tab={tab} posts={profile.posts} likes={profile.likes} received={profile.received} ready>
      <Contents tab={tab} face={person.face} feed={feed} grid={list.pictures} status={list.status} />
      <ListEnd list={list} />
    </ProfileView>
  );
}

export function UserPage() {
  const [params] = useSearchParams();
  const { handle = params.get('user') } = useParams();
  const viewer = useAccount()?.id;
  const selected = params.get('tab');
  const tab = selected === 'post' || selected === 'like' ? selected : 'feed';
  const person = sampleProfiles.find((profile) => profile.handle === handle);
  const id = Number(handle);

  return (
    <AppShell activeNav="explore" pageClassName="page-user">
      {person ? <DemoProfile key={person.handle} person={person} tab={tab} />
        : Number.isSafeInteger(id) && id > 0 && String(id) === handle
          ? <PublicProfile key={`${id}-${viewer}-${tab}`} id={id} tab={tab} />
          : <MissingProfile />}
    </AppShell>
  );
}
