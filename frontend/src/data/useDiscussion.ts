import { useEffect, useRef, useState } from 'react';
import type { CommentOrder, CommentView, Discussion } from '../../naiwa';
import { askToLogIn, asMember, getAccount } from './account';
import { api, explain } from './api';
import type { PictureComment, Vote } from './comments';
import { isDemo } from './samples';

function describe(pictureId: number, row: CommentView): PictureComment {
  return {
    id: String(row.id),
    pictureId,
    parentId: row.root_id === null ? null : String(row.root_id),
    replyTo: row.reply_to,
    author: { id: row.author.id, display_name: row.author.nickname, avatar_id: row.author.avatar_id },
    text: row.text,
    writtenAt: Date.parse(row.created_at),
    votes: {},
    real: row,
  };
}

/** 组件以图片和当前账号为 key，切换后不会复用上一个人的待审内容。 */
export function useDiscussion(pictureId: number, focus?: number) {
  const [page, setPage] = useState<Discussion>({ data: [], total: 0, next_offset: null });
  const [order, setOrder] = useState<CommentOrder>('hot');
  const [loading, setLoading] = useState(!isDemo);
  const [error, setError] = useState('');
  const version = useRef(0);
  const voting = useRef(new Set<number>());

  async function read(by: CommentOrder, offset = 0) {
    const run = ++version.current;
    setLoading(true);
    setError('');
    try {
      const next = await api.comments(pictureId, by, offset, focus);
      if (run !== version.current) return;
      setOrder(by);
      setPage((previous) => {
        if (!offset) return next;
        const ids = new Set(previous.data.map((row) => row.id));
        return { ...next, data: [...previous.data, ...next.data.filter((row) => !ids.has(row.id))] };
      });
    } catch (err) {
      if (run === version.current) setError(explain(err));
    } finally {
      if (run === version.current) setLoading(false);
    }
  }

  useEffect(() => {
    if (isDemo) return;
    void read('hot');
    return () => { version.current++; };
  }, [pictureId, focus]);

  // 离开页面后再回来，从服务器核对审核和删除结果。已翻页时保留当前阅读位置。
  useEffect(() => {
    if (isDemo || loading || page.data.filter((row) => !row.root_id).length > 20) return;
    const refresh = () => {
      if (!document.hidden) void read(order);
    };
    document.addEventListener('visibilitychange', refresh);
    return () => document.removeEventListener('visibilitychange', refresh);
  }, [order, loading, page]);

  async function send(text: string, target?: PictureComment) {
    const row = await asMember(api.addComment(pictureId, text, target?.real?.id));
    if (loading) {
      await read(order);
      return;
    }
    version.current++;
    setLoading(false);
    setError('');
    setPage((previous) => {
      if (previous.data.some((item) => item.id === row.id)) return previous;
      const next = previous.next_offset;
      return {
        data: row.root_id ? [...previous.data, row] : [row, ...previous.data],
        total: previous.total + 1,
        next_offset: next !== null && !row.root_id ? next + 1 : next,
      };
    });
  }

  async function vote(comment: PictureComment, choice: Vote) {
    if (!getAccount()) return askToLogIn('comment');
    const row = comment.real!;
    if (voting.current.has(row.id)) return;
    voting.current.add(row.id);
    try {
      const result = await asMember(api.voteComment(row.id, row.vote === choice ? null : choice));
      setPage((old) => ({
        ...old,
        data: old.data.map((item) => item.id === row.id ? { ...item, likes: result.likes, vote: result.choice } : item),
      }));
    } catch (err) {
      setError(explain(err));
    } finally {
      voting.current.delete(row.id);
    }
  }

  async function remove(id: string) {
    const row = page.data.find((item) => item.id === Number(id));
    if (!row) return false;
    const message = row.root_id ? '确定删除这条回复吗？' : '删除这条评论会同时删除下方所有回复，确定删除吗？';
    if (!window.confirm(message)) return false;
    try {
      await asMember(api.deleteComment(row.id));
      version.current++;
      setLoading(false);
      setPage((old) => {
        const data = old.data.filter((item) => item.id !== row.id && item.root_id !== row.id)
          .map((item) => item.reply_to_id === row.id ? { ...item, reply_to: null, reply_to_id: null } : item);
        const next = old.next_offset;
        return {
          data, total: old.total - (old.data.length - data.length),
          next_offset: next !== null && !row.root_id ? next - 1 : next,
        };
      });
      return true;
    } catch (err) {
      setError(explain(err));
      return false;
    }
  }

  return {
    comments: page.data.map((row) => describe(pictureId, row)),
    total: page.total, order, read, loading, error, send, vote, remove,
    more: page.next_offset === null ? undefined : () => read(order, page.next_offset!),
  };
}
