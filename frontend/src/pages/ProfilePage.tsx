import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { WallSkeleton } from '../components/PictureWall';
import { Bone, LoadingStatus } from '../components/Skeleton';
import { useAccount } from '../data/account';
import { EditProfileSheet } from '../features/profile/EditProfileSheet';
import { GuestProfile } from '../features/profile/GuestProfile';
import { HistoryPageSkeleton } from '../features/profile/HistorySkeleton';
import { MemberProfile } from '../features/profile/MemberProfile';
import { Notifications } from '../features/profile/Notifications';
import { Submissions } from '../features/profile/Submissions';
import { useEditSteps } from '../features/profile/useEditSteps';

export function ProfilePage() {
  const account = useAccount();
  const { screen, direction, openScreen, openEdit, goBack, closeSheet } = useEditSteps();
  const [searchParams, setSearchParams] = useSearchParams();
  const searchText = searchParams.get('q') ?? '';
  const tab = searchParams.get('tab');
  const [news, setNews] = useState(''); // 为什么回到了访客的样子，例如“已经退出登录”

  useEffect(() => {
    document.title = '奶蛙档案馆 — 个人中心';
  }, []);

  function handleSearchChange(value: string) {
    setSearchParams(value ? { q: value } : {}, { replace: true });
  }

  if (account === undefined) {
    if (tab === 'notifications' || tab === 'submissions') {
      return (
        <AppShell activeNav="profile" pageClassName="page-profile">
          <HistoryPageSkeleton messages={tab === 'notifications'} />
        </AppShell>
      );
    }
    return (
      <AppShell activeNav="profile" pageClassName="page-profile">
        <LoadingStatus />
        <div className="who who-divided skeleton" aria-hidden="true">
          <span className="photo sk" />
          <div className="who-text">
            <Bone width={96} height={20} />
            <Bone width={120} height={16} />
          </div>
          <div className="edit-open member-actions">
            <Bone width={88} height={44} />
            <Bone width={104} height={44} />
          </div>
        </div>
        <div aria-hidden="true">
          <div className="liked-title skeleton"><Bone width={108} height={24} /></div>
          <WallSkeleton />
        </div>
      </AppShell>
    );
  }

  if (!account) {
    return (
      <AppShell activeNav="profile" pageClassName="page-profile">
        <GuestProfile news={news} />
      </AppShell>
    );
  }

  if (tab === 'notifications') {
    return (
      <AppShell activeNav="profile" pageClassName="page-profile">
        <Notifications key={account.id} owner={account.id} />
      </AppShell>
    );
  }

  if (tab === 'submissions') {
    return (
      <AppShell activeNav="profile" pageClassName="page-profile">
        <Submissions key={`${account.id}-${searchParams.get('submission')}`} profile={account} />
      </AppShell>
    );
  }

  return (
    <AppShell
      activeNav="profile"
      pageClassName="page-profile"
      searchPlaceholder="搜索点赞记录"
      searchAriaLabel="搜索点赞记录"
      searchValue={searchText}
      onSearchChange={handleSearchChange}
      searchSuggests={false}
    >
      <MemberProfile profile={account} searchText={searchText} onEdit={openEdit} />
      {screen && (
        <EditProfileSheet
          key={account.id}
          screen={screen}
          direction={direction}
          profile={account}
          onOpen={openScreen}
          onBack={goBack}
          onClose={closeSheet}
          onLeave={(message) => {
            setNews(message);
            closeSheet();
          }}
        />
      )}
    </AppShell>
  );
}
