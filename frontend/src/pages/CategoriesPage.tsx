import type { CSSProperties, MouseEvent } from 'react';
import { useEffect, useLayoutEffect, useRef } from 'react';
import { useNavigationType, useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { Icon } from '../components/Icon';
import { listPictures } from '../data/pictures';
import { useVisitor } from '../data/visitor';
import { CollectionStrip } from '../features/categories/CollectionStrip';
import { TrendRows } from '../features/categories/TrendRows';

/** 横着移动一排话题或合集，让选中的露出来，尽量排在最前面。不用 scrollIntoView，因为它会连页面一起移动 */
function moveToChosen(row: HTMLElement) {
  const start = row.getBoundingClientRect().left + parseFloat(getComputedStyle(row).scrollPaddingLeft);
  const goals = [...row.querySelectorAll<HTMLElement>('[aria-pressed="true"]')]
    .filter((button) => button.offsetWidth > 0)
    .map((button) => Math.round(row.scrollLeft + button.getBoundingClientRect().left - start));
  // 每个话题有几遍。太靠左的那一遍移不到最前面，就用下一遍
  const goal = goals.find((left) => left >= 0);
  if (goal !== undefined) row.scrollTo({ left: goal, behavior: 'instant' });
}

export function CategoriesPage() {
  useVisitor();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigationType = useNavigationType();
  const headingRef = useRef<HTMLHeadingElement | null>(null);
  const lastPressRef = useRef({ name: '', time: 0 });

  useEffect(() => {
    document.title = '奶蛙档案馆 — 分类';
  }, []);

  // 选中的写在网址里，所以刷新、返回和分享以后还在。网址里的名字找不到图片时，显示全部
  const asked = { series: searchParams.get('series') ?? '', tag: searchParams.get('tag') ?? '' };
  const { series, tag } = listPictures(asked).length > 0 ? asked : { series: '', tag: '' };
  const pictures = listPictures({ series, tag });
  const names = [series, tag].filter(Boolean);

  // 从网址、链接或历史来到这里时，选中的可能在看不到的地方。
  // 在这一页点选用的是 REPLACE，那时它就在手指下面，不要动
  useLayoutEffect(() => {
    if (names.length === 0 || navigationType === 'REPLACE') return;
    document.querySelectorAll<HTMLElement>('.trend-row, .strip').forEach(moveToChosen);
  }, [series, tag]);

  // 选了一个，就放下原来的。再点一次选中的，也放下。连点两下只算一下
  function toggle(kind: 'series' | 'tag', name: string, event: MouseEvent) {
    const last = lastPressRef.current;
    if (name === last.name && event.timeStamp - last.time < 500) return;
    lastPressRef.current = { name, time: event.timeStamp };
    setSearchParams(names.includes(name) ? {} : { [kind]: name }, { replace: true });
  }

  function showAll() {
    if (names.length > 0) setSearchParams({}, { replace: true });
  }

  function handleShowAll() {
    showAll();
    // 按钮点过就消失了，所以把焦点接到标题上，用键盘的人才能从这里接着看
    requestAnimationFrame(() => headingRef.current?.focus({ preventScroll: true }));
  }

  return (
    <AppShell activeNav="categories" pageClassName="page-categories">
      <section className="part" aria-label="趋势">
        <h1>趋势</h1>
        <TrendRows
          chosen={tag}
          isStill={names.length > 0}
          onChoose={(topic, event) => toggle('tag', topic, event)}
          onShowAll={showAll}
        />
      </section>

      <section className="part" aria-label="分类合集">
        <h2>分类合集</h2>
        <CollectionStrip chosen={series} onChoose={(collection, event) => toggle('series', collection, event)} />
      </section>

      <section className="part" aria-label="图片">
        <div className="results">
          <h2 ref={headingRef} tabIndex={-1} aria-live="polite">
            {names.join(' · ') || '全部图片'} <span className="count">{pictures.length} 张</span>
          </h2>
          {names.length > 0 && (
            <button className="button label-lg" type="button" onClick={handleShowAll}>
              看全部图片
            </button>
          )}
        </div>
        <div className="gallery">
          {pictures.map((picture) => (
            <article key={picture.id} style={{ '--tint': picture.tint } as CSSProperties}>
              <a className="card" href={picture.href} aria-label={picture.label}>
                <img
                  loading="lazy"
                  src={picture.src}
                  alt={`${picture.title} ${picture.tag}`}
                  width={picture.width}
                  height={picture.height}
                />
              </a>
              {picture.liked && <Icon name="heart-filled" className="icon liked-mark" />}
            </article>
          ))}
        </div>
      </section>
    </AppShell>
  );
}
