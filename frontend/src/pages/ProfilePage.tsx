import type { CSSProperties, MouseEvent as ReactMouseEvent } from 'react';
import { useCallback, useEffect, useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigationType, useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { listPictures } from '../data/pictures';
import { switchVisitor, updateVisitor, useVisitor } from '../data/visitor';
import { EditProfileSheet, noteFor, type EditScreen } from '../features/profile/EditProfileSheet';
import { ProfileEmptyState } from '../features/profile/ProfileEmptyState';

export function ProfilePage() {
  const visitor = useVisitor();
  const [searchParams] = useSearchParams();
  const location = useLocation();
  const navigationType = useNavigationType();
  const openerRef = useRef<HTMLElement | null>(null);
  const noteTimerRef = useRef<number>(0);

  // 网址带 ?demo 时是示例账号奶蛙君，否则是访客自己的账号
  const isDemo = searchParams.has('demo');

  const [q, setQ] = useState('');
  // “编辑资料”里一层层打开的画面，例如 ['list', 'name']。每个画面在浏览器的历史里占一步，
  // 所以手机的返回手势和“返回”按钮一样，只退回上一个画面
  const [screens, setScreens] = useState<EditScreen[]>([]);
  // 填了还没有保存的内容，离开画面再回来还在
  const [drafts, setDrafts] = useState<Partial<Record<EditScreen, string>>>({});
  const [uploadError, setUploadError] = useState('');
  const [shareNote, setShareNote] = useState('');

  const screensRef = useRef(screens);
  screensRef.current = screens;
  const lastScreensRef = useRef(screens);

  useEffect(() => {
    document.title = '奶蛙档案馆 — 个人中心';
  }, []);

  // 点链接来到这里时，搜索是空的。打开和关掉图片是 POP，那时留着正在搜索的词
  useEffect(() => {
    if (navigationType !== 'POP') setQ('');
  }, [location.key, navigationType]);

  // 在画到屏幕上之前换好账号，不然会先闪一下另一个人的主页
  useLayoutEffect(() => {
    switchVisitor(isDemo ? 'demo' : 'new');
  }, [isDemo]);

  const showScreens = useCallback((nextScreens: EditScreen[]) => {
    if (nextScreens.length === screensRef.current.length) return;
    screensRef.current = nextScreens;
    setScreens(nextScreens);
    setUploadError('');
  }, []);

  useEffect(() => {
    const last = lastScreensRef.current;
    if (last === screens) return;
    lastScreensRef.current = screens;
    // 回到列表时，焦点放在刚才那一行。写好简介以后，当初点的按钮就不在了，所以改放在“编辑资料”上
    const row = document.querySelector<HTMLElement>(`[data-field="${last.at(-1)}"]`);
    const control = document.querySelector<HTMLElement>('.sheet-body :is(button, input, textarea)');
    const opener = openerRef.current?.isConnected ? openerRef.current : document.querySelector<HTMLElement>('.edit-open');
    (row ?? control ?? opener)?.focus({ preventScroll: true });
  }, [screens]);

  useEffect(() => {
    const followHistory = () => showScreens(window.history.state?.screens ?? []);
    window.addEventListener('popstate', followHistory);
    followHistory(); // 刷新以后，还停在原来的画面
    return () => {
      window.removeEventListener('popstate', followHistory);
      window.clearTimeout(noteTimerRef.current);
    };
  }, [showScreens]);

  function openScreen(screen: EditScreen) {
    const nextScreens = [...screensRef.current, screen];
    window.history.pushState({ ...window.history.state, screens: nextScreens }, '');
    showScreens(nextScreens);
  }

  function openEdit(screen: EditScreen, event: ReactMouseEvent<HTMLElement>) {
    openerRef.current = event.currentTarget;
    openScreen(screen);
  }

  // 先换画面，再退历史。历史退得慢，等它的话，连点两下“返回”会退出这个页面
  function goBack(count = 1) {
    showScreens(screensRef.current.slice(0, -count));
    window.history.go(-count);
  }

  const editing = screens.at(-1);

  function draftOf(field: EditScreen | undefined): string {
    if (!field || field === 'list') return '';
    return drafts[field] ?? visitor[field];
  }

  function setDraft(field: EditScreen, value: string | undefined) {
    setDrafts((prev) => ({ ...prev, [field]: value }));
    setUploadError('');
  }

  function handleSave() {
    if (!editing || editing === 'list') return;
    const draft = draftOf(editing);
    if (noteFor(editing, draft)?.isError) return;
    updateVisitor({ [editing]: draft.trim() });
    setDraft(editing, undefined);
    goBack();
  }

  async function handleShareProfile() {
    window.clearTimeout(noteTimerRef.current);
    const url = new URL(visitor.page, window.location.href).href;
    const canSharePage = window.matchMedia('(pointer: coarse)').matches && !!navigator.share;
    try {
      if (canSharePage) {
        await navigator.share({ title: document.title, url });
        return;
      }
      await navigator.clipboard.writeText(url);
      setShareNote('已复制链接');
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') return; // 打开了分享面板，又取消了
      setShareNote('没有成功，请复制网址');
    }
    noteTimerRef.current = window.setTimeout(() => setShareNote(''), 1600);
  }

  const handle = `@${visitor.handle || 'username'}`;

  // 点过赞的图片，新的在前。已经不在图库里的不算
  const listLiked = (query: string) => {
    const found = listPictures({ q: query });
    return visitor.liked
      .map((id) => found.find((picture) => picture.id === id))
      .filter((picture): picture is NonNullable<typeof picture> => Boolean(picture));
  };

  const likedCount = listLiked('').length;
  const isEmpty = likedCount === 0;
  const trimmedQ = isEmpty ? '' : q.trim();
  const pictures = listLiked(trimmedQ);
  const nothingFound = trimmedQ !== '' && pictures.length === 0;
  const status =
    trimmedQ &&
    (nothingFound
      ? `点赞记录里没有“${trimmedQ}”`
      : `“${trimmedQ}” 找到 ${pictures.length} 只奶蛙`);

  return (
    <AppShell
      activeNav="profile"
      pageClassName="page-profile"
      searchPlaceholder="搜索点赞记录"
      searchAriaLabel="搜索点赞记录"
      searchValue={q}
      onSearchChange={setQ}
    >
      <section className={`who${isEmpty ? '' : ' who-divided'}`} aria-label="个人资料">
        <div className="who-id">
          <div className="photo-box">
            <button className="photo-edit" type="button" aria-label="更换头像" onClick={(e) => openEdit('avatar', e)}>
              <img className="photo" src={visitor.avatar} alt="" />
            </button>
            {visitor.verified && (
              <span className="badge">
                <Icon name="verified" />
              </span>
            )}
          </div>
          <div className="who-text">
            <div className="who-name">
              <h1>{visitor.name}</h1>
              <span className="handle body-md">{handle}</span>
            </div>
            {visitor.bio ? (
              <p className="bio">{visitor.bio}</p>
            ) : (
              <button className="bio bio-empty" type="button" onClick={(e) => openEdit('bio', e)}>
                还没有简介，写一句话介绍自己吧。
              </button>
            )}
          </div>
        </div>

        <div className="who-actions label-lg">
          <button
            className="button edit-open"
            type="button"
            aria-haspopup="dialog"
            onClick={(e) => openEdit('list', e)}
          >
            编辑资料
          </button>
          <button className="button share" type="button" aria-label="分享主页" onClick={handleShareProfile}>
            <Icon name="share" />
            <span className="share-name">分享主页</span>
          </button>
          <p className="share-note label-md" role="status">
            {shareNote}
          </p>
        </div>
      </section>

      <section aria-label="点赞记录">
        {!isEmpty && (
          <h2 className="liked-title headline-md">
            点赞记录 <span className="liked-count body-md number">{likedCount} 张</span>
          </h2>
        )}

        <div role="status">{status && <p className="search-status title-md">{status}</p>}</div>
        {nothingFound && (
          <Link className="button label-lg" to={`/explore?${new URLSearchParams({ q: trimmedQ })}`}>
            在全部奶蛙里搜索
          </Link>
        )}

        <div className="gallery">
          {pictures.map((picture) => (
            <article key={picture.id} style={{ '--tint': picture.tint } as CSSProperties}>
              <a className="card" href={picture.href}>
                <img
                  loading="lazy"
                  src={picture.src}
                  alt={`${picture.title} ${picture.tag}`}
                  width={picture.width}
                  height={picture.height}
                />
              </a>
            </article>
          ))}
        </div>

        {isEmpty && <ProfileEmptyState />}
      </section>

      {editing && (
        <EditProfileSheet
          editing={editing}
          visitor={visitor}
          handle={handle}
          draft={draftOf(editing)}
          uploadError={uploadError}
          onOpenScreen={openScreen}
          onGoBack={() => goBack(1)}
          onClose={() => goBack(screens.length)}
          onDraftChange={(val) => setDraft(editing, val)}
          onUploadError={setUploadError}
          onSave={handleSave}
        />
      )}
    </AppShell>
  );
}
