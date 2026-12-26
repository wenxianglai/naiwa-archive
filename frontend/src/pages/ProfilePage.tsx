import { useEffect, useState } from 'react';
import { useLocation, useNavigationType } from 'react-router-dom';
import { AppShell } from '../components/AppShell';
import { useAccount } from '../data/account';
import { EditProfileSheet } from '../features/profile/EditProfileSheet';
import { GuestProfile } from '../features/profile/GuestProfile';
import { MemberProfile } from '../features/profile/MemberProfile';
import { useEditSteps } from '../features/profile/useEditSteps';

export function ProfilePage() {
  const account = useAccount();
  const location = useLocation();
  const navigationType = useNavigationType();
  const { screen, openScreen, openEdit, goBack, closeSheet } = useEditSteps();
  const [searchText, setSearchText] = useState('');
  const [news, setNews] = useState(''); // 为什么回到了访客的样子，例如“已经退出登录”

  useEffect(() => {
    document.title = '奶蛙档案馆 — 个人中心';
  }, []);

  // 点链接来到这里时，搜索是空的。打开和关掉图片是 POP，那时留着正在搜索的词
  useEffect(() => {
    if (navigationType !== 'POP') setSearchText('');
  }, [location.key, navigationType]);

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
      onSearchChange={setSearchText}
    >
      <MemberProfile profile={account} searchText={searchText} onEdit={openEdit} />
      {screen && (
        <EditProfileSheet
          key={account.id}
          screen={screen}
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
