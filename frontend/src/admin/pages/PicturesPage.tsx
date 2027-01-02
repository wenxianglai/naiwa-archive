import { NavIcon } from '../components/NavIcon';
// 图片：图片墙，筛选、排序、选中很多张一起改，和上传。
import { useLayoutEffect, useMemo, useRef, useState } from 'react';
import { flushSync } from 'react-dom';
import { useNavigate, useParams, useSearchParams } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { scrollToTop } from '../../scrollMotion';
import { PageData } from '../components/PageData';
import { PressButton } from '../components/PressButton';
import type { Picture } from '../data/api';
import { api } from '../data/api';
import { pictures, pictureWith, readLibrary } from '../data/library';
import { BatchDialog } from '../features/pictures/BatchDialog';
import { ContributorDialog } from '../features/pictures/ContributorDialog';
import type { Filter, Sort } from '../features/pictures/filter';
import { isFound, NO_FILTER, readFilter, sortPictures, writeFilter } from '../features/pictures/filter';
import { SeriesChips, StatusFilter, StatusTabs } from '../features/pictures/FilterBar';
import { PictureEditor, type EditorHandle } from '../features/pictures/PictureEditor';
import { PictureWall } from '../features/pictures/PictureWall';
import { startUpload } from '../features/pictures/uploads';
import { codeOf, count } from '../format';
import { useDrop, useTitle } from '../hooks';
import { say } from '../messages';
import { useCollectionMotion } from '../useCollectionMotion';

const PAGE = 30; // 一次多显示几张

export function PicturesPage() {
  useTitle('图片');
  return <PageData read={readLibrary} skeleton="pictures">{() => <Library />}</PageData>;
}

/** 画好以后，把键盘的焦点交给一张图片的那一行 */
interface FocusGoal {
  readonly id: number;
  /** 图片墙原来的顺序。这张图片不在筛选里了，就用它后面的一张代替，没有就用前面的 */
  readonly ids: readonly number[];
  readonly on: 'input' | '.row-button';
}

function nearest({ id, ids }: FocusGoal, found: readonly Picture[]): number {
  const at = Math.max(ids.indexOf(id), 0); // 从地址打开的，可能本来就不在里面
  const isStillThere = (other: number) => found.some((picture) => picture.id === other);
  const next = [...ids.slice(at), ...ids.slice(0, at).reverse()].find(isStillThere);
  return found.findIndex((picture) => picture.id === next);
}

function Library() {
  const all = pictures.use();
  const { code } = useParams();
  const navigate = useNavigate();
  const [params] = useSearchParams();
  const filter = useMemo(() => readFilter(params), [params]);
  const [words, setWords] = useState(filter.q); // 搜索框里的字，地址里的去掉了两边的空格
  const [sort, setSort] = useState<Sort>({ key: 'likes', direction: -1 });
  const [shown, setShown] = useState(PAGE);
  const wallRef = useCollectionMotion(
    '.picture-wall li',
    JSON.stringify([filter.series, filter.tag, filter.status.value, sort.key, sort.direction]),
  );
  const [selected, setSelected] = useState<ReadonlySet<number>>(new Set());
  const [editing, setEditing] = useState<'labels' | 'contributors' | null>(null);
  const [goal, setGoal] = useState<FocusGoal | null>(null);
  const firstChipRef = useRef<HTMLButtonElement>(null);
  const clearRef = useRef<HTMLButtonElement>(null);

  const found = useMemo(
    () => sortPictures(all.filter((picture) => isFound(picture, filter)), sort),
    [all, filter, sort],
  );
  const ids = found.map(({ id }) => id);
  const rows = found.slice(0, shown);
  const chosen = all.filter(({ id }) => selected.has(id));
  const isExpanded = shown > PAGE && rows.length > PAGE;

  const [collapsed, setCollapsed] = useState(false);
  const current = collapsed ? undefined : code ? pictureWith(Number(code.replace(/^NW-/, ''))) : rows[0];
  const editor = useRef<EditorHandle>(null);

  function beforeLeave(proceed: () => void) {
    if (editor.current) editor.current.beforeLeave(proceed);
    else proceed();
  }
  function show(id: number) {
    setCollapsed(false);
    writeAddress(filter, codeOf(id));
    const at = ids.indexOf(id);
    if (at >= shown) setShown(at + 1);
  }
  function openPicture(id: number) {
    const open = () => {
      flushSync(() => show(id));
      document.querySelector<HTMLElement>('.page-pictures .edit-layout')?.focus();
    };
    if (id === current?.id) open();
    else beforeLeave(open);
  }

  // 筛不中的图片不能还选着，不然会跟着一起下架。改了名称、合集或标签以后，也可能不在筛选里了
  const visible = chosen.filter((picture) => isFound(picture, filter));
  if (visible.length < chosen.length) setSelected(new Set(visible.map(({ id }) => id)));

  useDrop((selection) => {
    if (!document.querySelector('dialog[open]')) startUpload(selection); // 拖到了别的弹窗上，就不算
  });

  useLayoutEffect(() => {
    if (!goal) return;
    const at = nearest(goal, found);
    if (at >= shown) {
      setShown(at + 1); // 用方向键走得很远时，那一行还没有显示出来。显示了再来一次
      return;
    }
    const row = document.getElementById('rows')?.children[at];
    const target = row?.querySelector<HTMLElement>(goal.on) ?? clearRef.current;
    target?.focus({ preventScroll: goal.on === 'input' }); // 操作条收起来的时候，页面不要跟着跳
    setGoal(null);
  }, [goal, shown]);

  /** code 是打开的图片 */
  function writeAddress(next: Filter, openCode = '') {
    const pathname = openCode ? `/pictures/${openCode}` : '/pictures';
    navigate({ pathname, search: writeFilter(next).toString() }, { replace: true });
  }
  /** 筛选变了以后，从头翻页 */
  function changeFilter(change: Partial<Filter>, input?: string) {
    beforeLeave(() => {
      if (input !== undefined) setWords(input);
      setCollapsed(false);
      setShown(PAGE);
      writeAddress({ ...filter, ...change });
    });
  }
  function clearFilter() {
    changeFilter(NO_FILTER, '');
    firstChipRef.current?.focus(); // 刚按的按钮马上就不见了，会把键盘的焦点一起带走
  }

  function select(some: readonly number[], isSelected: boolean) {
    const next = new Set(selected);
    for (const id of some) {
      if (isSelected) next.add(id);
      else next.delete(id);
    }
    setSelected(next);
  }

  /** 清空选择，操作条就收起来了。焦点交还给最后选的那一行 */
  async function finishBatch(refresh?: () => Promise<void>) {
    const last = [...selected].at(-1)!;
    setSelected(new Set());
    await refresh?.();
    setGoal({ id: last, ids, on: 'input' });
  }

  const cancelScroll = useRef<(() => void) | null>(null);
  useLayoutEffect(() => () => cancelScroll.current?.(), [params, code]);

  function backToTop() {
    cancelScroll.current = scrollToTop(() => {
      firstChipRef.current?.focus({ preventScroll: true });
      setShown(PAGE);
    });
  }

  return (
    <main className="page page-pictures" data-drop="松手，上传这些图片" ref={wallRef}>
      <header className="tools">
        <h1 className="title-large">图片</h1>
        {all.length > 0 && (
          <div className="picture-tools">
            <StatusTabs status={filter.status} onChange={(status) => changeFilter({ status })} />
            <label className="search">
              <Icon name="search" />
              <input
                id="search"
                type="search"
                placeholder="名称、编号、标签、合集或投稿人"
                aria-label="搜索图片"
                value={words}
                onChange={(event) => changeFilter({ q: event.target.value.trim() }, event.target.value)}
              />
            </label>
            <div className="intake-buttons" role="group" aria-label="图片工具">
              <StatusFilter status={filter.status} onChange={(status) => changeFilter({ status })} />
              <button className="intake-action" data-primary type="button" id="open-upload" onClick={() => startUpload()}>
                <span className="intake-icon"><NavIcon name="submissions" /></span>
                上传图片
                <Icon name="chevron-right" />
              </button>
            </div>
          </div>
        )}
      </header>
      {all.length > 0 && (
        <SeriesChips series={filter.series} onChange={(series) => changeFilter({ series })} firstRef={firstChipRef} />
      )}

      {filter.tag && (
        <div className="active-tag" id="active-tag">
          <span>
            标签<b>{filter.tag}</b>
          </span>
          <button
            className="icon-button"
            type="button"
            aria-label="去掉标签筛选"
            onClick={() => {
              changeFilter({ tag: '' });
              firstChipRef.current?.focus();
            }}
          >
            <Icon name="close" />
          </button>
        </div>
      )}

      {code && !current && !collapsed && <p className="notice-enter" role="alert">没有找到这张图片，请检查编号。</p>}
      <div className="picture-browser">
        <div>
          {found.length > 0 && (
            <PictureWall
              current={current?.id}
              rows={rows}
              sort={sort}
              selected={selected}
              onSort={(next) => code ? setSort(next) : beforeLeave(() => setSort(next))}
              onSelect={select}
              onOpen={openPicture}
            />
          )}

          {(found.length > rows.length || isExpanded) && (
            <div className="more">
              {found.length > rows.length && (
                <button
                  className="button button-quiet button-small"
                  type="button"
                  id="more"
                  onClick={() => setShown(shown + PAGE)}
                >
                  查看更多
                  <Icon name="chevron-down" />
                </button>
              )}
              {isExpanded && (
                <button
                  className="button button-quiet button-small back-top"
                  type="button"
                  id="back-top"
                  onClick={backToTop}
                >
                  跳转上方
                  <Icon name="chevron-down" />
                </button>
              )}
            </div>
          )}

          {all.length === 0 && (
            <section className="empty" id="library-empty">
              <div className="empty-wall" aria-hidden="true">
                {Array.from({ length: 10 }, (_, i) => <i key={i} />)}
              </div>
              <h2 className="title-large">还没有图片</h2>
              <button className="button" id="open-upload" type="button" onClick={() => startUpload()}>
                <Icon name="upload" /> 上传图片
              </button>
            </section>
          )}
          {all.length > 0 && found.length === 0 && (
            <section className="empty notice-enter" id="no-results">
              <h2 className="title-large">没有找到图片</h2>
              <p>换个词，或者清除筛选再试试。</p>
              <button className="button button-quiet" type="button" ref={clearRef} onClick={clearFilter}>
                清除筛选
              </button>
            </section>
          )}
        </div>
        {current && (
          <PictureEditor
            ref={editor}
            key={current.id}
            picture={current}
            ids={ids}
            onShow={show}
            onClosed={() => beforeLeave(() => {
              setCollapsed(true);
              writeAddress(filter);
              setGoal({ id: current.id, ids, on: '.row-button' });
            })}
          />
        )}
      </div>

      {visible.length > 0 && (
        <BatchBar
          selected={visible}
          total={found.length}
          onSelectAll={() => select(ids, true)}
          onEdit={() => setEditing('labels')}
          onCredit={() => setEditing('contributors')}
          onFinish={finishBatch}
        />
      )}

      {editing === 'contributors' && (
        <ContributorDialog selected={visible} onSaved={() => finishBatch()} onClosed={() => setEditing(null)} />
      )}
      {editing === 'labels' && (
        <BatchDialog
          selected={visible}
          onSaved={() => finishBatch(readLibrary)}
          onClosed={() => setEditing(null)}
        />
      )}
    </main>
  );
}

interface BatchBarProps {
  readonly selected: readonly Picture[];
  /** 筛选出来的一共有几张 */
  readonly total: number;
  readonly onSelectAll: () => void;
  readonly onEdit: () => void;
  readonly onCredit: () => void;
  /** 做完了，收起操作条。给了 refresh 就先等它做完 */
  readonly onFinish: (refresh?: () => Promise<void>) => Promise<void>;
}

/** 选中一些图片以后，屏幕下方浮出的操作条 */
function BatchBar({ selected, total, onSelectAll, onEdit, onCredit, onFinish }: BatchBarProps) {
  const editRef = useRef<HTMLButtonElement>(null);
  const exportRef = useRef<HTMLButtonElement>(null);
  const shown = selected.filter(({ deleted }) => !deleted);
  const down = selected.filter(({ deleted }) => deleted);

  function selectAll() {
    flushSync(onSelectAll);
    (editRef.current?.disabled ? exportRef : editRef).current?.focus(); // 都选上以后，这个按钮就不见了
  }
  async function takeDown() {
    await api.takeDown(shown);
    await onFinish(readLibrary);
    say(`${count(shown.length)} 张图片已下架`, () => api.putUp(shown).then(readLibrary));
  }
  async function putUp() {
    await api.putUp(down);
    await onFinish(readLibrary);
    say(`${count(down.length)} 张图片已上架`, () => api.takeDown(down).then(readLibrary));
  }

  return (
    <div className="batch" id="batch-bar" role="group" aria-label="批量操作">
      <span id="batch-count">已选 {count(selected.length)} 张</span>
      {selected.length < total && (
        <button className="text-button" type="button" id="batch-all" onClick={selectAll}>
          选全部 {count(total)} 张
        </button>
      )}
      <button
        className="text-button"
        type="button"
        id="batch-edit"
        ref={editRef}
        disabled={shown.length === 0}
        onClick={onEdit}
      >
        改合集和标签
      </button>
      <button className="text-button" type="button" disabled={!shown.length} onClick={onCredit}>
        设置投稿人
      </button>
      <button
        className="text-button"
        type="button"
        id="batch-export"
        ref={exportRef}
        onClick={() => exportLabels(selected)}
      >
        导出标注
      </button>
      <PressButton className="text-button" id="batch-off" disabled={shown.length === 0} onPress={takeDown}>
        下架
      </PressButton>
      <PressButton className="text-button" id="batch-on" disabled={down.length === 0} onPress={putUp}>
        上架
      </PressButton>
      <button className="icon-button" type="button" aria-label="取消选择" onClick={() => onFinish()}>
        <Icon name="close" />
      </button>
    </div>
  );
}

/** 下载一个 manifest.json，写着这些图片的名称、合集和标签。格式和 docs/IMPORT.md 里的一样 */
function exportLabels(selected: readonly Picture[]): void {
  const table = Object.fromEntries(selected.map(({ filename, name, tag, series }) => [filename, { name, tag, series }]));
  const link = document.createElement('a');
  link.href = URL.createObjectURL(new Blob([JSON.stringify(table, null, 2)], { type: 'application/json' }));
  link.download = 'manifest.json';
  link.click();
  say(`${count(selected.length)} 张图片的标注已导出到 manifest.json`);
}
