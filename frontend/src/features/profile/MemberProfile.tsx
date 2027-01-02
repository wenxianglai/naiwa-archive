import type { MouseEvent } from 'react';
import { Link } from 'react-router-dom';
import type { Profile } from '../../../naiwa';
import { ListEnd } from '../../components/ListEnd';
import { PictureWall } from '../../components/PictureWall';
import { SearchResults } from '../../components/SearchResults';
import { avatarOf } from '../../data/account';
import { useUnread } from '../../data/notifications';
import { isDemo } from '../../data/samples';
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
  const unread = useUnread();
  // 刚取消的还在 list 里，再点一次赞就回到原来的地方
  const liked = list.pictures.filter((picture) => picture.liked);
  const count = list.total - (list.pictures.length - liked.length);
  const isEmpty = count === 0 && list.status === 'ready';

  const text = isEmpty ? '' : searchText.trim();
  const { found, word } = searchIn(liked, text);
  const isNothing = text !== '' && found.length === 0 && list.status === 'ready';

  return (
    <>
      <section className={`who${isEmpty ? '' : ' who-divided'}`} aria-label="个人资料">
        <button className="photo-edit" type="button" aria-label="更换头像" onClick={(event) => onEdit('avatar', event)}>
          <img className="photo" src={avatarOf(profile)} alt="" />
        </button>
        <div className="who-text">
          <h1>{profile.display_name}</h1>
          <p className="who-id label-md">
            {profile.login_name ? `用户名 ${profile.login_name}` : `数字账号 ${profile.id}`}
          </p>
          {profile.profile_public && (
            <Link className="public-link label-lg" to={`/user/${profile.id}`} state={{ fromProfile: true }}>
              查看公开主页
            </Link>
          )}
        </div>
        <div className="edit-open member-actions">
          <button className="label-lg" type="button" aria-haspopup="dialog" onClick={(event) => onEdit('list', event)}>
            编辑资料
          </button>
          <Link className="button label-lg" to="/profile?tab=submissions">我的投稿</Link>
          {!isDemo && <Link className="inbox-link label-lg" to="/profile?tab=notifications">
            消息通知
            {unread > 0 && <span className="inbox-count number" aria-label={`${unread} 条未读`}>{unread > 99 ? '99+' : unread}</span>}
          </Link>}
        </div>
      </section>

      <section aria-label="点赞记录">
        {!isEmpty && (
          <h2 className="liked-title headline-md">
            点赞记录 {count > 0 && <span className="liked-count body-md number">{count} 张</span>}
          </h2>
        )}

        <SearchResults query={list.status === 'ready' && !isEmpty ? text : null} pictures={found}>
          <div role="status">
            {(isNothing || (text !== '' && found.length > 0)) && (
              <p className="search-status title-md">
                <span className={isNothing ? 'notice-text' : undefined}>{describeResult(text, word, found.length)}</span>
              </p>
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
            <PictureWall list={{ pictures: found, status: list.status, hasMore: list.hasMore }} resetKey={text} label="点过赞的奶蛙" />
          )}
          <ListEnd list={list} />
        </SearchResults>
      </section>
    </>
  );
}
