import type { ReactNode } from 'react';
import { Bone, LoadingStatus } from '../../components/Skeleton';

/** 首次确认登录状态时保留标题和跳转链接。找回密码无需等待。 */
export function AccountFields({ waiting, signup, children }: {
  waiting: boolean;
  signup?: boolean;
  children: ReactNode;
}) {
  if (!waiting) return children;
  return (
    <>
      <LoadingStatus>正在确认登录状态…</LoadingStatus>
      <div className="skeleton account-wait" aria-hidden="true">
        {[0, 1].map((i) => (
          <div key={i}>
            <div className="field-label label-lg"><Bone width={i ? (signup ? 60 : 30) : 45} /></div>
            <Bone height={48} radius={14} />
            {(signup || !i) && <div className="field-hint"><Bone width={signup ? '78%' : '55%'} height={10} /></div>}
          </div>
        ))}
        <Bone height={48} />
      </div>
    </>
  );
}
