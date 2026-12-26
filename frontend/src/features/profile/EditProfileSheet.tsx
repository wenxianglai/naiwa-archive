// “编辑资料”对话框：一个列表，点一行打开那一项的画面。每一项怎么改由接口规定，见 docs/ACCOUNTS.md
import type { FormEvent, KeyboardEvent, ReactNode } from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Profile } from '../../../naiwa';
import { Icon } from '../../components/Icon';
import { avatarOf, changePassword, deleteAccount, logOut, renewRecoveryCode, saveProfile } from '../../data/account';
import { explain, isError } from '../../data/api';
import { checkNewPassword, checkNickname } from '../auth/authValidation';
import { PasswordField, Problem, TextField } from '../auth/fields';
import { RecoveryCard } from '../auth/RecoveryCard';
import { type Problems, useAuthForm } from '../auth/useAuthForm';
import { AvatarChoices } from './AvatarChoices';
import type { EditDirection, EditScreen } from './useEditSteps';

const TITLES: Record<EditScreen, string> = {
  list: '编辑资料',
  avatar: '头像',
  nickname: '昵称',
  password: '修改密码',
  recovery: '换恢复码',
  logout: '退出登录',
  delete: '注销账号',
};

interface EditProfileSheetProps {
  readonly screen: EditScreen;
  readonly direction: EditDirection;
  readonly profile: Profile;
  readonly onOpen: (screen: EditScreen) => void;
  /** 从一个画面退回上一个 */
  readonly onBack: (from: EditScreen) => void;
  readonly onClose: () => void;
  /** 这个账号在这里已经退出了。message 说明为什么 */
  readonly onLeave: (message: string) => void;
}

export function EditProfileSheet({ screen, direction, profile, onOpen, onBack, onClose, onLeave }: EditProfileSheetProps) {
  const titleRef = useRef<HTMLHeadingElement | null>(null);
  const { valueOf, field, passwordField, otherProblem, isSending, submit, forgetSecrets } = useAuthForm({
    nickname: profile.username,
  });
  const [avatarId, setAvatarId] = useState(profile.avatar_id);
  const [avatarsVersion, setAvatarsVersion] = useState(0); // 加一就重新取头像列表
  const [nextCode, setNextCode] = useState(''); // 换好以后，接口给的新恢复码
  const [isDeleting, setIsDeleting] = useState(false); // 看过说明，还是要注销
  const step = screen === 'recovery' && nextCode ? 'new-code'
    : screen === 'delete' && isDeleting ? 'confirm-delete'
    : screen;

  const lastHeight = useRef(0);
  const measureBody = useCallback((body: HTMLDivElement | null) => {
    if (!body) return;
    const reduced = window.matchMedia('(prefers-reduced-motion: reduce)');
    const from = lastHeight.current;
    let resize: Animation | undefined;
    const stop = () => resize?.cancel();
    if (from && !reduced.matches) {
      const to = body.offsetHeight;
      if (from !== to) {
        resize = body.animate([{ height: `${from}px` }, { height: `${to}px` }], {
          duration: 240,
          easing: getComputedStyle(body).getPropertyValue('--overlay-ease'),
        });
        reduced.addEventListener('change', stop);
      }
    }
    return () => {
      // 只记住换页瞬间的高度，连续返回时也不用保留上一页的表单。
      lastHeight.current = body.offsetHeight;
      reduced.removeEventListener('change', stop);
      stop();
    };
  }, []);

  useEffect(() => {
    forgetSecrets();
    setNextCode('');
    setIsDeleting(false);
  }, [screen]);

  // 同一个画面里换了内容。刚才按的按钮不在了，所以焦点放在标题上
  useEffect(() => {
    if (nextCode || isDeleting) titleRef.current?.focus();
  }, [nextCode, isDeleting]);

  function explainProblem(error: unknown): Problems {
    if (isError(error, 'AUTH_REQUIRED')) onLeave('登录已经过期');
    if (isError(error, 'INVALID_AVATAR')) setAvatarsVersion((version) => version + 1);
    return { [isError(error, 'INVALID_CREDENTIALS') ? 'password' : 'other']: explain(error) };
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nickname = valueOf('nickname').trim();
    const password = valueOf('password');
    const newPassword = valueOf('new-password');
    const passwordProblem = password ? '' : '请填写现在的密码';

    const save = (found: Problems, send: () => Promise<void>) => void submit(found, send, explainProblem);
    switch (screen) {
      case 'avatar':
        return save({}, async () => {
          if (avatarId !== profile.avatar_id) await saveProfile({ avatar_id: avatarId });
          onBack(screen);
        });
      case 'nickname':
        return save({ nickname: checkNickname(nickname) }, async () => {
          if (nickname !== profile.username) await saveProfile({ username: nickname });
          onBack(screen);
        });
      case 'password':
        return save({ password: passwordProblem, 'new-password': checkNewPassword(newPassword) }, async () => {
          await changePassword(password, newPassword);
          onLeave('密码改好了');
        });
      case 'recovery':
        return save({ password: passwordProblem }, async () => setNextCode(await renewRecoveryCode(password)));
      case 'logout':
        return save({}, async () => {
          await logOut();
          onLeave('已经退出登录');
        });
      case 'delete':
        return save({ password: passwordProblem }, async () => {
          await deleteAccount(password);
          onLeave('账号已经注销');
        });
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLFormElement>) {
    if (event.nativeEvent.isComposing) return; // 正在用输入法选字
    if (event.key === 'Escape' && !nextCode) onBack(screen);

    // 让焦点留在面板里：在最后一个控件上按 Tab 回到第一个，按 Shift + Tab 则相反
    if (event.key === 'Tab') {
      const controls = [...event.currentTarget.querySelectorAll<HTMLElement>('button, input')];
      const first = controls[0];
      const last = controls.at(-1);
      const [edge, next] = event.shiftKey ? [first, last] : [last, first];
      if (event.target === edge && next) {
        event.preventDefault();
        next.focus();
      }
    }
  }

  const row = (to: EditScreen, value?: ReactNode) => (
    <button className="row" type="button" data-screen={to} onClick={() => onOpen(to)}>
      <span className="row-line">
        <span className="row-label">{TITLES[to]}</span>
        <span className="row-value">{value}</span>
        <Icon name="chevron-right" />
      </span>
    </button>
  );

  const currentPassword = (
    <PasswordField {...passwordField()} label="现在的密码" autoComplete="current-password" />
  );
  const problem = <Problem problem={otherProblem} />;
  const canSave = screen === 'avatar' || screen === 'nickname' || screen === 'password';

  return (
    <div className="edit">
      {/* 正在看新的恢复码时，点到外面不关。关掉就再也看不到了 */}
      <button
        className="scrim"
        type="button"
        aria-label="关闭编辑资料"
        tabIndex={-1}
        onClick={() => !nextCode && onClose()}
      />

      <form
        className="sheet"
        data-direction={step === screen ? direction : 'forward'}
        role="dialog"
        aria-modal="true"
        aria-label={TITLES[screen]}
        noValidate
        onSubmit={handleSubmit}
        onKeyDown={handleKeyDown}
      >
        <div className="sheet-top">
          {screen !== 'list' && !nextCode && (
            <button className="sheet-button sheet-back" type="button" aria-label="返回" onClick={() => onBack(screen)}>
              <Icon name="chevron-left" />
            </button>
          )}
          <h2 key={step} ref={titleRef} tabIndex={-1}>
            {nextCode ? '新的恢复码' : TITLES[screen]}
          </h2>
          {/* key 不同，React 才不会把“保存”改成“关闭”。否则连点两下“保存”，第二下会关掉整个面板 */}
          {screen === 'list' && (
            <button key="close" className="sheet-button sheet-close" type="button" aria-label="关闭" onClick={onClose}>
              <Icon name="close" />
            </button>
          )}
          {canSave && (
            <button key="save" className="save" type="submit" aria-disabled={isSending} aria-busy={isSending}>
              {isSending ? '保存中' : '保存'}
            </button>
          )}
        </div>

        <div className="sheet-body" key={step} ref={measureBody}>
          {screen === 'list' && (
            <>
              <div className="rows">
                {row('avatar', <img className="portrait" src={avatarOf(profile)} alt="" />)}
                {row('nickname', profile.username)}
                <div className="row">
                  <span className="row-line">
                    <span className="row-label">用户 ID</span>
                    <span className="row-value number">{profile.id}</span>
                  </span>
                </div>
              </div>
              <div className="rows">
                {row('password')}
                {row('recovery')}
                {row('logout')}
                {row('delete')}
              </div>
            </>
          )}

          {screen === 'avatar' && (
            <div className="screen">
              <img className="portrait portrait-large" src={avatarOf({ avatar_id: avatarId })} alt="" />
              <AvatarChoices key={avatarsVersion} chosenId={avatarId} onChoose={setAvatarId} />
              {problem}
            </div>
          )}

          {screen === 'nickname' && (
            <div className="screen">
              <TextField {...field('nickname')} label="昵称" autoComplete="nickname" />
              <p className="hint">2 到 20 个字。后面的 #{profile.id} 是你的用户 ID，不会变。</p>
              {problem}
            </div>
          )}

          {screen === 'password' && (
            <div className="screen">
              {currentPassword}
              <PasswordField
                {...passwordField('new-password')}
                label="新密码"
                autoComplete="new-password"
                placeholder="6 到 15 位"
              />
              <p className="hint">改好以后，所有设备都要用新密码重新登录。恢复码不变。</p>
              {problem}
            </div>
          )}

          {screen === 'recovery' && !nextCode && (
            <div className="screen">
              <p className="hint">忘了密码时，要用恢复码换一个新密码。换了恢复码以后，旧的马上就不能用了。</p>
              {currentPassword}
              {problem}
              <button className="button sheet-main" type="submit" aria-disabled={isSending} aria-busy={isSending}>
                {isSending ? '正在换…' : '换一个新的'}
              </button>
            </div>
          )}
          {screen === 'recovery' && nextCode && (
            <div className="screen">
              <RecoveryCard userId={profile.id} code={nextCode} />
              <button className="button sheet-main" type="button" onClick={() => onBack(screen)}>
                存好了
              </button>
            </div>
          )}

          {screen === 'logout' && (
            <div className="screen">
              <p className="hint">再登录时要用 ID {profile.id} 和密码。忘了密码的话，还要有恢复码。</p>
              {problem}
              <button className="button sheet-main" type="submit" aria-disabled={isSending} aria-busy={isSending}>
                {isSending ? '正在退出…' : '退出登录'}
              </button>
            </div>
          )}

          {screen === 'delete' && !isDeleting && (
            <div className="screen">
              <p className="hint">
                昵称、头像和点赞记录会从网站上删掉，找不回来，ID {profile.id} 也不能再登录。以前的备份里可能还会留一段时间。
              </p>
              <button className="button sheet-main" type="button" onClick={() => onBack(screen)}>
                我再想想
              </button>
              <button className="button sheet-main sheet-danger" type="button" onClick={() => setIsDeleting(true)}>
                继续注销
              </button>
            </div>
          )}
          {screen === 'delete' && isDeleting && (
            <div className="screen">
              <p className="hint">真的要注销 {profile.display_name} 吗？注销以后不能撤销。</p>
              {currentPassword}
              {problem}
              <button
                className="button sheet-main sheet-danger"
                type="submit"
                aria-disabled={isSending}
                aria-busy={isSending}
              >
                {isSending ? '正在注销…' : '永久注销'}
              </button>
            </div>
          )}
        </div>
      </form>
    </div>
  );
}
