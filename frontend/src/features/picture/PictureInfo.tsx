// 图片详情里的信息：编号和名字、点赞、标签、所在的系列和档案信息
import type { RefObject } from 'react';
import { Link } from 'react-router-dom';
import type { PublicPerson } from '../../../naiwa';
import { Icon } from '../../components/Icon';
import { Bone, LoadingStatus } from '../../components/Skeleton';
import { useAccount } from '../../data/account';
import { api } from '../../data/api';
import { allPictures, usePictures, type PictureItem } from '../../data/pictures';
import { publicFace, usePicturePeople } from '../../data/publicProfiles';

function People({ picture }: { picture: PictureItem }) {
  const people = usePicturePeople(picture);
  const account = useAccount();
  if (people === undefined) {
    return (
      <div className="picture-people skeleton" aria-hidden="true">
        <section>
          <Bone width={68} />
          <div>
            {[0, 1, 2].map((i) => <span className="picture-person" key={i}><Bone width={36} height={36} /></span>)}
          </div>
        </section>
      </div>
    );
  }
  if (!people || (!people.contributor && !people.likers.length)) return null;

  function link(person: PublicPerson, withName = false) {
    return (
      <Link key={person.id} className="picture-person label-lg" aria-label={`查看${person.nickname}的主页`}
        to={person.id === account?.id ? '/profile' : `/user/${person.id}`} state={{ fromPicture: picture.id }}>
        <img src={publicFace(person)} alt="" />
        {withName && <span>{person.nickname}</span>}
      </Link>
    );
  }

  return (
    <div className="picture-people">
      {people.contributor && <section><h2 className="label-lg">投稿人</h2>{link(people.contributor, true)}</section>}
      {people.likers.length > 0 && (
        <section>
          <h2 className="label-lg">最近公开点赞</h2>
          <div>{people.likers.map((person) => link(person))}</div>
        </section>
      )}
    </div>
  );
}

/** 图片所在的系列。封面是系列里点赞最多的图片，和张数在同一次回答里 */
function SeriesCard({ series }: { series: string }) {
  const { pictures, total, status } = usePictures(allPictures({ series, sort: 'likes' }, 1));
  const cover = pictures[0];
  return (
    <section>
      <h2 className="label-lg">收录在</h2>
      <Link className="picture-series" to={`/categories?${new URLSearchParams({ series })}`}>
        <span className="picture-series-cover">
          {cover ? <img src={api.image(cover.id, 320)} alt="" /> : status === 'loading' && (
            <span className="skeleton" aria-hidden="true"><Bone width={40} height={40} radius={8} /></span>
          )}
        </span>
        <span className="picture-series-text">
          <span className="label-lg">{series}</span>
          <span className="picture-series-count label-md">{total > 0 && `${total} 项 · `}@naiwa_archive</span>
        </span>
      </Link>
    </section>
  );
}

function LikeButton({ picture }: { picture: PictureItem }) {
  const { likes, likeNote, liked, heart, toggleLiked } = picture;
  return (
    <button type="button" aria-label={`点赞，${likeNote ?? likes}`} aria-pressed={liked} onClick={toggleLiked}>
      <Icon name={heart} />
      {likeNote ? <span className="notice-text">{likeNote}</span> : likes}
    </button>
  );
}

function Facts({ picture }: { picture: PictureItem }) {
  const { addedOn, series, width, height } = picture;
  const facts = [
    ['收录时间', addedOn],
    ['所属系列', series],
    ['分辨率', `${width} × ${height}`],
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
  /** 页面把焦点放到标题上，也看它是不是滚到顶栏后面了 */
  readonly headingRef: RefObject<HTMLHeadingElement | null>;
}

export function PictureInfo({ code, picture, headingRef }: PictureInfoProps) {
  return (
    <div className="picture-info" aria-busy={!picture}>
      <div className="picture-heading">
        <div className="picture-title">
          {picture?.name && <p className="picture-code number">{code}</p>}
          <h1 ref={headingRef} className="headline-lg number" tabIndex={-1}>
            {picture?.title ?? code}
          </h1>
        </div>
        {/* 一开始就留好位置，按钮来到时标题不会跳 */}
        <div className="picture-pills label-lg number">
          {picture ? <LikeButton picture={picture} /> : <div className="skeleton"><Bone width={88} height={44} /></div>}
        </div>
        {!picture && (
          <div className="picture-tags skeleton" aria-hidden="true">
            <Bone width={64} height={28} />
            <Bone width={88} height={28} />
          </div>
        )}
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

      {picture && <People key={picture.id} picture={picture} />}
      {picture?.series && <SeriesCard series={picture.series} />}

      {picture ? <Facts picture={picture} /> : (
        <>
          <LoadingStatus />
          <div className="picture-facts-wait skeleton" aria-hidden="true">
            <Bone width={52} />
            <div className="picture-series">
              <Bone width={40} height={40} radius={8} />
              <div className="picture-series-text">
                <Bone width={64} />
                <Bone width={120} height={10} />
              </div>
            </div>
            <Bone width={68} />
            {[98, 132, 76].map((width) => (
              <div key={width}><Bone width={68} /><Bone width={width} /></div>
            ))}
          </div>
        </>
      )}
    </div>
  );
}
