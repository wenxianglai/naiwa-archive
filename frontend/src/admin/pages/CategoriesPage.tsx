// 合集和趋势：给一种名字改名、换封面、新建和删除，一次改一个。趋势就是标签。
import { useLayoutEffect, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { revealInPage } from '../../scrollMotion';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import { useConfirmation } from '../components/useConfirmation';
import type { Kind, Picture } from '../data/api';
import { api, imageOf } from '../data/api';
import { chooseCovers, copyCovers, COVER_COUNT, coversAmong } from '../data/covers';
import { names, readLibrary } from '../data/library';
import { CategoryDialog } from '../features/categories/CategoryDialog';
import { CoverCandidates } from '../features/categories/CoverCandidates';
import { CoverDialog } from '../features/categories/CoverDialog';
import { useCategories, useOnline } from '../features/categories/useCategories';
import { codeOf, count, nameOf } from '../format';
import { useTitle } from '../hooks';
import { LONGEST_NAME } from '../labels';
import { say } from '../messages';
import { useCollectionMotion } from '../useCollectionMotion';

const TITLE = { series: '合集', tag: '趋势' };
const WORD = { series: '合集', tag: '标签' };

export function CategoriesPage({ kind }: { kind: Kind }) {
  useTitle(TITLE[kind]);
  return (
    <PageData read={readLibrary} skeleton={kind === 'tag' ? 'trends' : 'categories'}>
      {() => <Categories kind={kind} />}
    </PageData>
  );
}

function Categories({ kind }: { kind: Kind }) {
  const { ask, confirmation } = useConfirmation();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const online = useOnline();
  const categories = useCategories(kind, online);
  const [unused, setUnused] = useState(false);
  const [query, setQuery] = useState('');
  const [destination, setDestination] = useState('');
  const [partial, setPartial] = useState(false);
  const [undoChange, setUndoChange] = useState<{ source: string; run: () => Promise<void> } | null>(null);
  const visible = categories.filter(({ name, total }) =>
    (!unused || !total) && name.toLowerCase().includes(query.trim().toLowerCase()));
  const topCount = Math.max(1, categories[0]?.total ?? 0);
  const formRef = useRef<HTMLFormElement>(null);
  const inputRef = useRef<HTMLInputElement>(null);
  const showRef = useRef<HTMLButtonElement>(null);
  const galleryRef = useRef<HTMLElement>(null);
  const cancelScroll = useRef<(() => void) | null>(null);
  useLayoutEffect(() => () => cancelScroll.current?.(), [kind]);
  const listRef = useCollectionMotion('.category-list > li, .tag-row');
  // 打开的名字。'' 是正在新建，还没有保存过，null 是一个名字也没有
  const [open, setOpen] = useState(() => {
    const isKnown = categories.some(({ name }) => name === params.get(kind));
    return isKnown ? params.get(kind) : (categories[0]?.name ?? null);
  });
  const [text, setText] = useState(open ?? '');
  const coversRef = useCollectionMotion('img', open);
  const [problem, setProblem] = useState('');
  const [drafted, setDrafted] = useState<readonly number[]>([]); // 新建时选的封面，是图片的编号
  const [slot, setSlot] = useState<number | null>(null); // 正在换第几格封面
  const [isGalleryOpen, setIsGalleryOpen] = useState(false);
  const gridRef = useCollectionMotion('.gallery-card > img', isGalleryOpen ? 'gallery' : open === '' ? 'new' : null);
  const word = WORD[kind];
  const category = categories.find(({ name }) => name === open);
  const covers = category ? category.covers : coversAmong(kind, drafted, online, []);

  function show(name: string | null) {
    setOpen(name);
    setText(name ?? '');
    setProblem('');
    setDrafted([]);
    setIsGalleryOpen(false);
    setPartial(false);
    setDestination('');
    if (name) navigate({ search: `?${kind}=${encodeURIComponent(name)}` }, { replace: true });
  }
  function handleOpen(name: string) {
    if (name !== open) flushSync(() => show(name));
    if (formRef.current) cancelScroll.current = revealInPage(formRef.current);
  }
  function handleCreate() {
    if (open !== '') flushSync(() => show(''));
    inputRef.current?.focus();
  }
  function handleRevert() {
    setText(open!);
    setProblem('');
    setDrafted([]);
  }
  function handleShowGallery() {
    flushSync(() => setIsGalleryOpen(true));
    if (galleryRef.current) cancelScroll.current = revealInPage(galleryRef.current, 'start');
  }
  function handleHideGallery() {
    setIsGalleryOpen(false);
    showRef.current?.focus(); // 回到打开它的地方，不然手机上会停在所有名字的最下面
  }

  /** 后台做好以后：重新读图库，打开 name，再告诉用户 */
  async function finish(name: string | null, said: string, undo?: () => Promise<void>) {
    await readLibrary();
    show(name ?? names.get()[kind][0]?.name ?? null);
    say(said, undo);
  }

  async function save() {
    const name = text.trim();
    if (!name) return setProblem('请输入名称');
    if ([...name].length > LONGEST_NAME) return setProblem(`最多 ${LONGEST_NAME} 个字符`);
    if (name === open) return say(`「${name}」已保存`); // 名称没有改
    try {
      if (!open) {
        await api.createName(kind, name);
        chooseCovers(kind, name, drafted);
        await finish(name, `「${name}」已保存${drafted.length > 0 ? '，封面仅本机预览' : ''}`);
        return;
      }
      if (category?.total && !await ask({
        icon: kind === 'series' ? 'series' : 'tags', title: `重命名${word}`, action: '确认改名',
        message: `将「${open}」改为「${name}」？将影响 ${count(category.total)} 张图库图片，待审草稿保持原样。`,
      })) return;
      await api.rename(kind, open, name);
      copyCovers(kind, open, name);
      await finish(name, `「${name}」已保存`, async () => {
        await api.rename(kind, name, open);
        await finish(open, `「${open}」已还原`);
      });
    } catch (error) {
      setProblem((error as Error).message);
    }
  }

  async function remove() {
    const name = open!;
    try {
      await api.deleteName(kind, name);
      await finish(null, `「${name}」已删除`, async () => {
        await api.createName(kind, name);
        await finish(name, `「${name}」已还原`);
      });
    } catch (error) {
      setProblem((error as Error).message);
    }
  }

  return (
    <main className="page page-categories" data-kind={kind} ref={gridRef}>
      {confirmation}
      {undoChange && <PressButton className="text-button category-undo" onPress={async () => {
        await undoChange.run();
        setUndoChange(null);
        await finish(undoChange.source, '已还原');
      }}>撤销上次整理 · {undoChange.source}</PressButton>}
      <header className="tools">
        <h1 className="title-large">{TITLE[kind]}</h1>
        {categories.length > 0 && (
          <div className="category-tools">
            <label className="search">
              <Icon name="search" />
              <input type="search" value={query} placeholder="搜索" aria-label={`搜索${word}`}
                onChange={(e) => setQuery(e.target.value)} />
            </label>
            <button type="button" className="chip" aria-pressed={unused} onClick={() => setUnused(!unused)}>
              未使用 <b>{count(categories.filter((item) => !item.total).length)}</b>
            </button>
            <button className="button button-small" type="button" id="create" onClick={handleCreate}>
              <Icon name="plus" />
              新建{word}
            </button>
          </div>
        )}
      </header>
      <div className="split" ref={listRef}>
        <section aria-label={TITLE[kind]}>
          {categories.length > 0 && !visible.length && <p className="muted">没有符合条件的{word}</p>}
          {visible.length > 0 && kind === 'series' && (
            <ul className="category-list">
              {visible.map(({ name, total, covers, shown }) => (
                <li key={name}>
                  <button
                    className="category-row"
                    type="button"
                    aria-pressed={name === open}
                    onClick={() => handleOpen(name)}
                  >
                    <span className="trio">
                      {covers.length === 0 && <Icon name="categories" />}
                      {covers.map((picture) => (
                        <Cover key={picture.id} picture={picture} />
                      ))}
                    </span>
                    <span className="category-name">
                      <b>{name}</b>
                      <small>{count(total)} 张 · 在架 {count(shown.length)} 张</small>
                    </span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          {visible.length > 0 && kind === 'tag' && (
            <div className="trend-list">
              {visible.map(({ name, total, shown, covers: [first] }, index) => (
                <button
                  className="tag-row"
                  key={name}
                  type="button"
                  aria-pressed={name === open}
                  onClick={() => handleOpen(name)}
                >
                  <span className="rank">{index + 1}</span>
                  {first ? <Cover picture={first} /> : <Icon name="hash" />}
                  <b>{name}</b>
                  <span className="meter" aria-hidden="true"><i style={{ width: `${total / topCount * 100}%` }} /></span>
                  <small className="muted">{count(total)} 张 · 在架 {count(shown.length)} 张</small>
                </button>
              ))}
            </div>
          )}
        </section>

        {open === null ? (
          <section className="empty" id="editor-empty">
            {kind === 'series' ? (
              <div className="empty-stack" aria-hidden="true">
                <i /><i />
                <span><i /><i /><i /></span>
              </div>
            ) : (
              <div className="empty-tags" aria-hidden="true">
                {[[76, 104, 64], [92, 60, 112, 72], [68, 96]].map((row) => (
                  <div key={row.length}>{row.map((width) => <i key={width} style={{ width }} />)}</div>
                ))}
              </div>
            )}
            <h2 className="title-large">还没有{word}</h2>
            <button className="button" type="button" id="create" onClick={handleCreate}>
              <Icon name="plus" /> 新建{word}
            </button>
          </section>
        ) : (
          <form
            className="edit-form"
            id="editor"
            aria-label={open ? `编辑${word}` : `新建${word}`}
            ref={formRef}
            onSubmit={(event) => event.preventDefault()} // 在名称里按回车，浏览器会按“保存”。不用真的提交
          >
            <div className="field">
              <label htmlFor="name">名称</label>
              <input
                id="name"
                type="text"
                autoComplete="off"
                ref={inputRef}
                aria-invalid={problem !== ''}
                value={text}
                onChange={(event) => {
                  setText(event.target.value);
                  setProblem('');
                }}
              />
              {problem && (
                <p className="problem notice-enter" key={problem} id="name-problem" role="alert">
                  {problem}
                </p>
              )}
            </div>

            <div>
              <span className="label">封面　<span className="muted">仅本机预览</span></span>
              <div className="covers" ref={coversRef}>
                {Array.from({ length: COVER_COUNT[kind] }, (_, index) => {
                  const picture = covers[index];
                  if (!picture) return <span key={index} />;
                  if (!open) return <Cover key={index} picture={picture} />; // 新建时在下面的候选图片里选
                  return (
                    <button
                      className="cover-slot"
                      key={index}
                      type="button"
                      title="点击更换封面"
                      aria-label={kind === 'tag' ? '更换封面' : `更换第 ${index + 1} 张封面`}
                      onClick={() => setSlot(index)}
                    >
                      <Cover key={picture.id} picture={picture} />
                      <span>更换</span>
                    </button>
                  );
                })}
              </div>
            </div>

            {category && (
              <button className="category-usage" id="view-link" type="button" ref={showRef} onClick={handleShowGallery}
                aria-label={`查看这个${word}的图片，共 ${count(category.total)} 张，在架 ${count(category.shown.length)} 张`}>
                <b>{count(category.total)} 张 · 在架 {count(category.shown.length)} 张</b>
                <Icon name="chevron-down" />
              </button>
            )}
            {category && categories.length > 1 && (
              <div className="transfer-options">
                <span className="label">{kind === 'tag' ? '合并到另一个标签' : '合并或移动'}</span>
                {kind === 'series' && (
                  <>
                    <div className="tabs" role="group" aria-label="整理方式">
                      <button type="button" aria-pressed={!partial} onClick={() => setPartial(false)}>合并整个合集</button>
                      <button type="button" aria-pressed={partial} onClick={() => setPartial(true)}>移动部分图片</button>
                    </div>
                    <p className="muted">目标</p>
                  </>
                )}
                <div className="picks" role="group" aria-label={`目标${word}`}>
                  {categories.filter(({ name }) => name !== open).map(({ name }) => (
                    <button type="button" key={name} className="chip" aria-haspopup="dialog"
                      onClick={() => setDestination(name)}>{name}</button>
                  ))}
                </div>
              </div>
            )}
            <div className="form-actions">
              {category?.total === 0 && (
                <PressButton className="text-button" id="delete" onPress={remove}>
                  删除
                </PressButton>
              )}
              <div className="button-pair">
                {(text !== open || drafted.length > 0) && (
                  <button className="button button-quiet button-small" type="button" id="revert" onClick={handleRevert}>
                    还原
                  </button>
                )}
                <PressButton className="button button-small button-save" type="submit" id="save" onPress={save}>
                  保存
                </PressButton>
              </div>
            </div>
          </form>
        )}
      </div>

      {category && isGalleryOpen && (
        <section className="inline-gallery" aria-labelledby="gallery-title" ref={galleryRef}>
          <div className="head">
            <h2 className="title" id="gallery-title">
              {category.name}（{count(category.shown.length)} 张）
            </h2>
            <button className="button button-small button-quiet" type="button" onClick={handleHideGallery}>
              收起
            </button>
          </div>
          <div className="gallery-grid">
            {category.shown.map(({ id, digest, name }) => (
              <Link className="gallery-card" key={id} to={`/pictures/${codeOf(id)}`}>
                <img src={imageOf(id, 320, digest)} alt={nameOf({ id, name })} loading="lazy" decoding="async" />
              </Link>
            ))}
          </div>
        </section>
      )}

      {open === '' && online.length > 0 && (
        <CoverCandidates kind={kind} pictures={online} chosen={drafted} onChoose={setDrafted} />
      )}

      {category && destination && (
        <CategoryDialog kind={kind} category={category} categories={categories}
          initialTarget={destination} initialPartial={partial} close={() => setDestination('')}
          done={async (target, message, run) => {
            setDestination('');
            setUndoChange({ source: category.name, run });
            setUnused(false);
            setQuery('');
            await finish(target, message);
          }} />
      )}

      {category && slot !== null && (
        <CoverDialog
          kind={kind}
          category={category}
          pictures={category.shown.length > 0 ? category.shown : online}
          slot={slot}
          onClosed={() => setSlot(null)}
        />
      )}
    </main>
  );
}

const Cover = ({ picture: { id, digest } }: { picture: Picture }) => (
  <img src={imageOf(id, 320, digest)} alt="" loading="lazy" />
);
