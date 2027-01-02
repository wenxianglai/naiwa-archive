import { useEffect, useState } from 'react';
import { useSearchParams } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { useAccount } from '../data/account';
import { EditProfileSheet } from '../features/profile/EditProfileSheet';
import { GuestProfile } from '../features/profile/GuestProfile';
import { MemberProfile } from '../features/profile/MemberProfile';
import { useEditSteps } from '../features/profile/useEditSteps';

export function ProfilePage() {
  const account = useAccount();
  const { screen, direction, openScreen, openEdit, goBack, closeSheet } = useEditSteps();
  const [searchParams, setSearchParams] = useSearchParams();
  const searchText = searchParams.get('q') ?? '';
  const [news, setNews] = useState(''); // 为什么回到了访客的样子，例如“已经退出登录”

  useEffect(() => {
    document.title = '奶蛙档案馆 — 个人中心';
  }, []);

  function handleSearchChange(value: string) {
    const next = new URLSearchParams(searchParams);
    if (value) next.set('q', value);
    else next.delete('q');
    setSearchParams(next, { replace: true });
  }

  if (!account) {
    return (
      <AppShell activeNav="profile" pageClassName="page-profile">
        <GuestProfile news={news} />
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
