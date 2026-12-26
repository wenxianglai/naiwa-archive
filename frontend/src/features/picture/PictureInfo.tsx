// 图片详情里的信息：编号和名字、点赞和收藏、标签、所在的系列和档案信息
import type { RefObject } from 'react';
import { Link } from 'react-router-dom';
import { Icon } from '../../components/Icon';
import { api } from '../../data/api';
import { toggleBookmark, useIsBookmarked } from '../../data/bookmarks';
import { allPictures, usePictures, type PictureItem } from '../../data/pictures';
import type { PictureSize } from '../../data/sizes';

/** 图片所在的系列。封面是系列里点赞最多的图片，和张数在同一次回答里 */
function SeriesCard({ series }: { series: string }) {
  const { pictures, total } = usePictures(allPictures({ series, sort: 'likes' }, 1));
  const cover = pictures[0];
  return (
    <section>
      <h2 className="label-lg">收录在</h2>
      <Link className="picture-series" to={`/categories?${new URLSearchParams({ series })}`}>
        <span className="picture-series-cover">{cover && <img src={api.image(cover.id, 320)} alt="" />}</span>
        <span className="picture-series-text">
          <span className="label-lg">{series}</span>
          <span className="picture-series-count label-md">{total > 0 && `${total} 项 · `}@naiwa_archive</span>
        </span>
      </Link>
    </section>
  );
}

function Pills({ picture }: { picture: PictureItem }) {
  const { id, likes, likeNote, liked, heart, toggleLiked } = picture;
  const isSaved = useIsBookmarked(id);
  return (
    <>
      <button type="button" aria-label={`点赞，${likeNote ?? likes}`} aria-pressed={liked} onClick={toggleLiked}>
        <Icon name={heart} />
        {likeNote ?? likes}
      </button>
      <button className="picture-save" type="button" aria-pressed={isSaved} onClick={() => toggleBookmark(id)}>
        <Icon name={isSaved ? 'star-filled' : 'star'} />
        {isSaved ? '已收藏' : '收藏'}
      </button>
    </>
  );
}

function Facts({ picture, original }: { picture: PictureItem; original: PictureSize | null }) {
  const { firstSeen, addedOn, author, series } = picture;
  const facts = [
    ['出现时间', firstSeen],
    ['收录时间', addedOn],
    ['作者', author],
    ['所属系列', series],
    ['分辨率', original ? `${original.width} × ${original.height}` : ''], // 原图来到以前先留好位置
  ];
  return (
    <section>
      <h2 className="label-lg">档案信息</h2>
      <dl className="picture-facts body-md">
        {facts.map(
          ([name, value]) =>
            value !== null && (
              <div key={name}>
                <dt>{name}</dt>
                <dd>{value}</dd>
              </div>
            ),
        )}
      </dl>
    </section>
  );
}

interface PictureInfoProps {
  readonly code: string;
  /** 直接打开图片的网址时，要等接口回答才有 */
  readonly picture: PictureItem | undefined;
  /** 原图的大小，载入以前是 null */
  readonly original: PictureSize | null;
  /** 页面把焦点放到标题上，也看它是不是滚到顶栏后面了 */
  readonly headingRef: RefObject<HTMLHeadingElement | null>;
}

export function PictureInfo({ code, picture, original, headingRef }: PictureInfoProps) {
  return (
    <div className="picture-info">
      <div className="picture-heading">
        <div className="picture-title">
          {picture?.name && <p className="picture-code number">{code}</p>}
          <h1 ref={headingRef} className="headline-lg number" tabIndex={-1}>
            {picture?.name ?? code}
          </h1>
        </div>
        {/* 一开始就留好位置，按钮来到时标题不会跳 */}
        <div className="picture-pills label-lg number">{picture && <Pills picture={picture} />}</div>
        {picture && picture.tags.length > 0 && (
          <div className="picture-tags label-md">
            {picture.tags.map((tag) => (
              <Link key={tag} to={`/categories?${new URLSearchParams({ tag })}`}>
                #{tag}
              </Link>
            ))}
          </div>
        )}
      </div>

      {picture?.series && <SeriesCard series={picture.series} />}

      {picture && <Facts picture={picture} original={original} />}
    </div>
  );
}
