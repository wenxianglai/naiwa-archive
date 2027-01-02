import { useEffect, useState } from 'react';
import type { PicturePeople, ProfileEvent, ProfileTab, PublicPage, PublicPerson } from '../../naiwa';
import type { Activity } from './samples';
import { avatarOf, useAccount } from './account';
import { api, isError } from './api';
import { describePicture, type PictureItem } from './pictures';

export function publicFace(person: PublicPerson) {
  return person.has_custom_avatar ? api.publicAvatar(person.id) : avatarOf(person);
}

export function usePicturePeople(picture: PictureItem) {
  const [people, setPeople] = useState<PicturePeople | null>();
  const viewer = useAccount()?.id;
  useEffect(() => {
    let active = true;
    api.picturePeople(picture.id).then(
      (result) => { if (active) setPeople(result); },
      () => { if (active) setPeople(null); },
    );
    return () => { active = false; };
  }, [picture, viewer]);
  return people;
}

const localTime = new Intl.DateTimeFormat('zh-CN', {
  year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
});

function eventKey(row: ProfileEvent) {
  return row.kind === 'comment' ? 'comment' + row.comment_id : row.kind + row.picture.id;
}

// 不持久化别人的资料或点赞关联。重新进入和换账号都从第一页核实可见性。
export function usePublicProfile(id: number, tab: ProfileTab) {
  const [page, setPage] = useState<PublicPage>();
  const [status, setStatus] = useState<'loading' | 'ready' | 'failed'>('loading');
  const [missing, setMissing] = useState(false);
  const [request, setRequest] = useState<{ cursor?: string }>({});

  useEffect(() => {
    let active = true;
    setStatus('loading');
    api.publicProfile(id, { tab, include_comments: tab === 'feed', cursor: request.cursor }).then((result) => {
      if (!active) return;
      setPage((previous) => {
        if (!previous || !request.cursor) return result;
        const seen = new Set(previous.data.map(eventKey));
        return {
          ...result,
          liked_ids: [...previous.liked_ids, ...result.liked_ids],
          data: [...previous.data, ...result.data.filter((row) => !seen.has(eventKey(row)))],
        };
      });
      setStatus('ready');
    }).catch((error) => {
      if (!active) return;
      if (isError(error, 'NOT_FOUND')) {
        setPage(undefined);
        setMissing(true);
      } else if (request.cursor && isError(error, 'INVALID_CURSOR')) {
        setPage(undefined);
        setRequest({});
      } else {
        setStatus('failed');
      }
    });
    return () => { active = false; };
  }, [id, tab, request]);

  const liked = new Set(page?.liked_ids);
  const feed = (page?.data ?? []).map((row): Activity => {
    const event = {
      at: row.at,
      time: localTime.format(new Date(row.at)).replaceAll('/', '-'),
      pictures: [describePicture(row.picture, liked.has(row.picture.id))],
    };
    if (row.kind !== 'comment') return { ...event, kind: row.kind };
    return {
      ...event, kind: 'talk', commentId: String(row.comment_id), text: row.text,
      isReply: row.is_reply, replyTo: row.reply_to ?? undefined,
    };
  });
  const list = {
    status,
    source: { key: `user/${id}/${tab}` },
    pictures: feed.map((entry) => entry.pictures[0]),
    hasMore: !!page?.next_cursor,
    loadMore: () => { if (page?.next_cursor) setRequest({ cursor: page.next_cursor }); },
    retry: () => setRequest({ ...request }),
  };
  return { profile: page?.profile, feed, list, missing };
}
