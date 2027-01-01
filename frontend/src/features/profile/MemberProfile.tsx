import type { MouseEvent } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import type { Profile } from '../../../naiwa';
import { ListEnd } from '../../components/ListEnd';
import { MediaFilter, mediaTypeOf } from '../../components/MediaFilter';
import { PictureWall } from '../../components/PictureWall';
import { avatarOf } from '../../data/account';
import { likedPictures, usePictures } from '../../data/pictures';
import { searchIn } from '../../data/search';
import { ProfileEmptyState } from './ProfileEmptyState';
import type { EditScreen } from './useEditSteps';

interface MemberProfileProps {
  readonly profile: Profile;
  /** 正在点赞记录里搜索的词 */
  readonly searchText: string;
  readonly onEdit: (screen: EditScreen, event: MouseEvent<HTMLElement>) => void;
}

/** 搜索的结果。word 是实际搜索的词 */
function describeResult(text: string, word: string, count: number): string {
  if (count === 0) return `点赞记录里没有“${text}”`;
  const found = `找到 ${count} 只奶蛙`;
  return word === text ? `“${text}” ${found}` : `点赞记录里没有“${text}”，改搜“${word}”，${found}`;
}

/** 登录以后的个人主页：资料和点赞记录 */
export function MemberProfile({ profile, searchText, onEdit }: MemberProfileProps) {
  const list = usePictures(likedPictures);
  const [params] = useSearchParams();
  const format = mediaTypeOf(params);
  // 刚取消的还在 list 里，再点一次赞就回到原来的地方
  const liked = list.pictures.filter((picture) => picture.liked);
  const count = list.total - (list.pictures.length - liked.length);
  const isEmpty = count === 0 && list.status === 'ready';

  const text = isEmpty ? '' : searchText.trim();
  // /me/likes 已取完整个已点赞列表，和原有的个人搜索共用同一批数据。
  const filtered = format ? liked.filter(({ record }) => (record.media_type ?? 'static') === format) : liked;
  const { found, word } = searchIn(filtered, text);
  const isNothing = text !== '' && found.length === 0 && list.status === 'ready';

  return (
    <>
      <section className={`who${isEmpty ? '' : ' who-divided'}`} aria-label="个人资料">
        <button className="photo-edit" type="button" aria-label="更换头像" onClick={(event) => onEdit('avatar', event)}>
          <img className="photo" src={avatarOf(profile)} alt="" />
        </button>
        <div className="who-text">
          <h1>{profile.display_name}</h1>
          <p className="who-id label-md">{profile.login_name ? '登录用户名 ' + profile.login_name : '用户 ID ' + profile.id}</p>
        </div>
        <button
          className="button edit-open label-lg"
          type="button"
          aria-haspopup="dialog"
          onClick={(event) => onEdit('list', event)}
        >
          编辑资料
        </button>
      </section>

      <section aria-label="点赞记录">
        {!isEmpty && (
          <h2 className="liked-title headline-md">
            已点赞 {count > 0 && <span className="liked-count body-md number">{count} 张</span>}
          </h2>
        )}
        {!isEmpty && <MediaFilter />}

        <div role="status">
          {(isNothing || (text !== '' && found.length > 0)) && (
            <p className="search-status title-md">{describeResult(text, word, found.length)}</p>
          )}
          {!isEmpty && !text && format && list.status === 'ready' && !filtered.length && (
            <p className="search-status title-md">已点赞中没有这个格式的图片</p>
          )}
        </div>
        {isNothing && (
          <Link className="button label-lg" to={`/explore?${new URLSearchParams({ q: text })}`}>
            在全部奶蛙里搜索
          </Link>
        )}

        {isEmpty ? (
          <ProfileEmptyState>
            <h2>还没有点赞记录</h2>
            <p>给奶蛙点个赞，下次就能在这里找到它。</p>
            <Link className="button label-lg" to="/explore">
              去探索
            </Link>
          </ProfileEmptyState>
        ) : (
          <PictureWall list={{ pictures: found, status: list.status, hasMore: list.hasMore }} label="点过赞的奶蛙">
            {(picture, image) => (
              <Link className="card" to={picture.href} aria-label={picture.label}>
                {image}
              </Link>
            )}
          </PictureWall>
        )}
        <ListEnd list={list} />
      </section>
    </>
  );
}
