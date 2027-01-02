// “编辑资料”对话框：一个列表，点一行打开那一项的画面。每一项怎么改由接口规定，见 docs/ACCOUNTS.md
import type { ChangeEvent, FormEvent, KeyboardEvent, ReactNode } from 'react';
import { useCallback, useEffect, useRef, useState } from 'react';
import type { Profile } from '../../../naiwa';
import { Icon, type IconName } from '../../components/Icon';
import { avatarOf, changePassword, deleteAccount, logOut, logOutAll, renewRecoveryCode, saveProfile, uploadAvatar, useAvatarChoices } from '../../data/account';
import { explain, isError } from '../../data/api';
import { checkLoginName, checkNewPassword, checkNickname, newPasswordHint } from '../auth/authValidation';
import { PasswordField, Problem, TextField } from '../auth/fields';
import { RecoveryCard } from '../auth/RecoveryCard';
import { type Problems, useAuthForm } from '../auth/useAuthForm';
import { AvatarChoices } from './AvatarChoices';
import type { EditDirection, EditScreen } from './useEditSteps';

const TITLES: Record<EditScreen, string> = {
  list: '账号设置',
  avatar: '头像',
  nickname: '昵称',
  visibility: '公开主页',
  'login-name': '设置用户名',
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

const MAX_AVATAR_BYTES = 5 * 1024 * 1024;
const ALLOWED_AVATAR_TYPES = new Set(['image/png', 'image/jpeg', 'image/webp']);

type AvatarSelection =
  | { readonly kind: 'preset'; readonly id: number | null }
  | { readonly kind: 'current-custom'; readonly version: string }
  | { readonly kind: 'upload'; readonly file: File; readonly previewUrl: string };

function initialAvatar(profile: Profile): AvatarSelection {
  return profile.custom_avatar
    ? { kind: 'current-custom', version: profile.custom_avatar }
    : { kind: 'preset', id: profile.avatar_id };
}

function previewOf(selection: AvatarSelection): string {
  switch (selection.kind) {
    case 'preset':
      return avatarOf({ avatar_id: selection.id, custom_avatar: null });
    case 'current-custom':
      return avatarOf({ avatar_id: null, custom_avatar: selection.version });
    case 'upload':
      return selection.previewUrl;
  }
}

export function EditProfileSheet({ screen, direction, profile, onOpen, onBack, onClose, onLeave }: EditProfileSheetProps) {
  const loginName = profile.login_name;
  const loginAccount = loginName ? `用户名 ${loginName}` : `数字账号 ${profile.id}`;
  const title = screen === 'login-name' && loginName ? '用户名' : TITLES[screen];
  const titleRef = useRef<HTMLHeadingElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const { valueOf, field, passwordField, otherProblem, isSending, submit, forgetSecrets } = useAuthForm({
    nickname: profile.username,
  });
  const [avatar, setAvatar] = useState<AvatarSelection>(() => initialAvatar(profile));
  const [visible, setVisible] = useState(profile.profile_public);
  const [showLikes, setShowLikes] = useState(profile.likes_public);
  const [bio, setBio] = useState(profile.bio ?? '');
  const [uploadProblem, setUploadProblem] = useState('');
  const { avatars, allowCustomAvatar, reload } = useAvatarChoices(screen === 'avatar');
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
    setUploadProblem('');
    if (screen === 'avatar') setAvatar(initialAvatar(profile));
    if (screen === 'visibility') {
      setVisible(profile.profile_public);
      setShowLikes(profile.likes_public);
      setBio(profile.bio ?? '');
    }
  }, [screen]);

  useEffect(() => {
    if (avatar.kind !== 'upload') return;
    return () => URL.revokeObjectURL(avatar.previewUrl);
  }, [avatar]);

  // 同一个画面里换了内容。刚才按的按钮不在了，所以焦点放在标题上
  useEffect(() => {
    if (nextCode || isDeleting) titleRef.current?.focus();
  }, [nextCode, isDeleting]);

  function explainProblem(error: unknown): Problems {
    if (isError(error, 'AUTH_REQUIRED')) onLeave('登录已经过期');
    if (isError(error, 'WEAK_PASSWORD')) return { 'new-password': explain(error) };
    if (isError(error, 'INVALID_AVATAR')) reload();
    if (screen === 'avatar' && avatar.kind === 'upload' && isError(error, 'FORBIDDEN')) {
      setAvatar(initialAvatar(profile));
      reload();
      return { other: '目前无法上传图片，请选择官方头像' };
    }
    if (isError(error, 'LOGIN_NAME_TAKEN')) return { 'login-name': explain(error) };
    return { [isError(error, 'INVALID_CREDENTIALS') ? 'password' : 'other']: explain(error) };
  }

  function handleAvatarFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = '';
    if (!file || !allowCustomAvatar) return;
    if (file.type && !ALLOWED_AVATAR_TYPES.has(file.type)) {
      setUploadProblem('请选择 PNG、JPEG 或 WebP 格式的图片');
      return;
    }
    if (file.size > MAX_AVATAR_BYTES) {
      setUploadProblem('头像图片不能超过 5 MB');
      return;
    }
    setUploadProblem('');
    setAvatar({ kind: 'upload', file, previewUrl: URL.createObjectURL(file) });
  }

  function handleChoosePreset(id: number | null) {
    setUploadProblem('');
    setAvatar({ kind: 'preset', id });
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nickname = valueOf('nickname').trim();
    const password = valueOf('password');
    const newPassword = valueOf('new-password');
    const passwordProblem = password ? '' : '请填写现在的密码';

    const save = (found: Problems, send: () => Promise<void>) => void submit(found, send, explainProblem);
    switch (screen) {
      case 'visibility':
        return save({}, async () => {
          await saveProfile({ profile_public: visible, likes_public: visible && showLikes, bio: bio.trim() });
          onBack(screen);
        });
      case 'avatar':
        return save({}, async () => {
          switch (avatar.kind) {
            case 'current-custom':
              break;
            case 'upload':
              if (!allowCustomAvatar) return;
              await uploadAvatar(avatar.file);
              break;
            case 'preset':
              if (profile.custom_avatar || avatar.id !== profile.avatar_id) {
                await saveProfile({ avatar_id: avatar.id });
              }
              break;
          }
          onBack(screen);
        });
      case 'nickname':
        return save({ nickname: checkNickname(nickname) }, async () => {
          if (nickname !== profile.username) await saveProfile({ username: nickname });
          onBack(screen);
        });
      case 'login-name': {
        if (loginName) return;
        const chosenName = valueOf('login-name').trim();
        return save({ 'login-name': checkLoginName(chosenName), password: passwordProblem }, async () => {
          await saveProfile({ login_name: chosenName, current_password: password });
          onBack(screen);
        });
      }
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
        if (!isDeleting) return;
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
      const controls = [...event.currentTarget.querySelectorAll<HTMLElement>('button, input:not([hidden])')];
      const first = controls[0];
      const last = controls[controls.length - 1];
      const [edge, next] = event.shiftKey ? [first, last] : [last, first];
      if (event.target === edge && next) {
        event.preventDefault();
        next.focus();
      }
    }
  }

  const row = (to: EditScreen, icon: IconName, value?: ReactNode, danger = false) => (
    <button
      className={`settings-row${danger ? ' settings-row-danger' : ''}`}
      type="button"
      data-screen={to}
      onClick={() => onOpen(to)}
    >
      <Icon name={icon} className="icon settings-row-icon" />
      <span className="settings-row-label">{TITLES[to]}</span>
      {value !== undefined && <span className="settings-row-value">{value}</span>}
      <Icon name="chevron-right" className="icon settings-row-chevron" />
    </button>
  );

  const currentPassword = (
    <PasswordField {...passwordField()} label="现在的密码" autoComplete="current-password" placeholder=" " />
  );
  const problem = <Problem problem={otherProblem} />;
  const canSave = screen === 'avatar' || screen === 'nickname' || screen === 'password' || screen === 'visibility'
    || (screen === 'login-name' && !loginName);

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
        aria-label={title}
        noValidate
        onSubmit={handleSubmit}
        onKeyDown={handleKeyDown}
      >
        <div className="sheet-top">
          {screen === 'list' ? (
            <>
              <button key="close" className="sheet-button sheet-close" type="button" aria-label="关闭" onClick={onClose}>
                <Icon name="close" />
              </button>
              <div className="sheet-brand" aria-hidden="true">
                <span className="sheet-brand-logo" />
                <span>奶蛙档案馆</span>
              </div>
            </>
          ) : (
            <>
              {!nextCode && (
                <button className="sheet-button sheet-back" type="button" aria-label="返回" onClick={() => onBack(screen)}>
                  <Icon name="chevron-left" />
                </button>
              )}
              <h2 key={step} ref={titleRef} tabIndex={-1}>
                {nextCode ? '新的恢复码' : title}
              </h2>
              {/* key 不同，React 才不会把“保存”改成“关闭”。否则连点两下“保存”，第二下会关掉整个面板 */}
              {canSave && (
                <button
                  key="save"
                  className="sheet-button save"
                  type="submit"
                  aria-label={isSending ? '保存中' : '保存'}
                  aria-disabled={isSending}
                  aria-busy={isSending}
                >
                  <Icon name="check" />
                </button>
              )}
            </>
          )}
        </div>

        <div className="sheet-body" key={step} ref={measureBody}>
          {screen === 'list' && (
            <div className="account-hub">
              <div className="account-hero">
                <h2 ref={titleRef} tabIndex={-1} className="account-title">
                  账号设置
                </h2>
                <p className="account-subtitle">管理你的个人资料与登录安全</p>
              </div>

              <button className="account-card" type="button" data-screen="avatar" onClick={() => onOpen('avatar')}>
                <img className="account-card-avatar" src={avatarOf(profile)} alt="" />
                <span className="account-card-meta">
                  <span className="account-card-name">{profile.username}</span>
                  <span className="account-card-id">{loginAccount}</span>
                </span>
                <span className="account-card-action">更换头像</span>
                <Icon name="chevron-right" className="icon account-card-chevron" />
              </button>

              <div className="settings-card">
                {row('nickname', 'person', profile.username)}
                {row('visibility', 'share', profile.profile_public ? '已公开' : '仅自己可见')}
                {!loginName && row('login-name', 'hash')}
                {row('password', 'shield')}
                {row('recovery', 'key')}
              </div>

              <div className="settings-card">
                {row('logout', 'logout')}
                {row('delete', 'delete', undefined, true)}
              </div>
            </div>
          )}

          {screen === 'avatar' && (
            <div className="screen">
              <img className="portrait portrait-large" src={previewOf(avatar)} alt="" />
              <AvatarChoices
                avatars={avatars}
                onRetry={reload}
                chosenId={avatar.kind === 'preset' ? avatar.id : undefined}
                onChoose={handleChoosePreset}
              />
              {allowCustomAvatar && (
                <div className="avatar-actions">
                  <input
                    ref={fileInputRef}
                    type="file"
                    accept="image/png,image/jpeg,image/webp"
                    hidden
                    onChange={handleAvatarFile}
                  />
                  <button
                    className="button avatar-upload label-lg"
                    type="button"
                    disabled={isSending}
                    onClick={() => fileInputRef.current?.click()}
                  >
                    <Icon name="upload" />
                    <span>上传自己的图片</span>
                  </button>
                </div>
              )}
              <Problem problem={uploadProblem || otherProblem} />
            </div>
          )}

          {screen === 'visibility' && (
            <div className="screen">
              <div className="settings-card">
                <label className="settings-row">
                  <span className="settings-row-label">公开主页</span>
                  <input type="checkbox" checked={visible} onChange={(event) => {
                    setVisible(event.target.checked);
                    if (!event.target.checked) setShowLikes(false);
                  }} />
                </label>
                <label className="settings-row">
                  <span className="settings-row-label">公开喜欢列表</span>
                  <input type="checkbox" disabled={!visible} checked={showLikes}
                    onChange={(event) => setShowLikes(event.target.checked)} />
                </label>
              </div>
              <p className="hint">开启主页后，所有人都能看到你的昵称、编号、头像、简介、已收录的投稿和审核通过的评论与回复。昵称和登录用户名相同时，建议先修改昵称。</p>
              <p className="hint">公开喜欢列表后，图片点赞会显示在主页动态和图片详情里。给图片、评论或回复点赞时，对方也能在通知中看到你的昵称和头像。关闭任一公开设置后，点赞通知只显示「有人」。</p>
              <p className="hint">关闭主页也会关闭喜欢列表。已通过的评论和回复仍会显示你的昵称和头像。</p>
              <div className="field-card">
                <TextField id="bio" label="个人简介（选填）" autoComplete="off" placeholder="最多 80 个字"
                  maxLength={80} value={bio} onText={setBio} />
              </div>
              {problem}
            </div>
          )}

          {screen === 'nickname' && (
            <div className="screen">
              <div className="field-card">
                <TextField {...field('nickname')} label="昵称" autoComplete="nickname" placeholder=" " />
              </div>
              <p className="hint">昵称只用于展示，登录请用{loginName ? '用户名' : '数字账号'}。请用 2 到 20 个汉字、字母、数字或下划线，不要加空格或标点。</p>
              {problem}
            </div>
          )}

          {screen === 'login-name' && (
            <div className="screen">
              {loginName ? (
                <p className="hint">登录时可以使用{loginAccount}。</p>
              ) : (
                <>
                  <div className="field-card">
                    <TextField
                      {...field('login-name')}
                      label="用户名"
                      autoComplete="username"
                      placeholder=" "
                    />
                    {currentPassword}
                  </div>
                  <p className="hint">用户名用于登录，保存后不能更改，英文字母不区分大小写。请用 2 到 20 个汉字、字母、数字或下划线，并至少包含一个汉字或字母。</p>
                </>
              )}
              {problem}
            </div>
          )}

          {screen === 'password' && (
            <div className="screen">
              <div className="field-card">
                {currentPassword}
                <PasswordField
                  {...passwordField('new-password')}
                  label="新密码"
                  autoComplete="new-password"
                  placeholder=" "
                  hint={newPasswordHint(valueOf('new-password'))}
                />
              </div>
              <p className="hint">改好以后，所有设备都要用新密码重新登录。恢复码不变。</p>
              {problem}
            </div>
          )}

          {screen === 'recovery' && !nextCode && (
            <div className="screen">
              {currentPassword}
              {problem}
              <button className="button sheet-main" type="submit" aria-disabled={isSending} aria-busy={isSending}>
                {isSending ? '正在更换…' : '更换恢复码'}
              </button>
              <p className="hint">恢复码用于忘记密码时重置密码，更换后旧恢复码将立即失效。</p>
            </div>
          )}
          {screen === 'recovery' && nextCode && (
            <div className="screen">
              <RecoveryCard
                userId={profile.id}
                loginName={loginName}
                code={nextCode}
                continueLabel="完成"
                onContinue={() => onBack(screen)}
              />
            </div>
          )}

          {screen === 'logout' && (
            <div className="screen">
              <p className="hint">
                重新登录时，请输入{loginName ? `用户名「${loginName}」` : `数字账号 ${profile.id}`}和密码。忘记密码时需要恢复码。
              </p>
              {problem}
              <button className="button sheet-main" type="submit" aria-disabled={isSending} aria-busy={isSending}>
                {isSending ? '正在退出…' : '仅退出当前设备'}
              </button>
              <button
                className="button sheet-main sheet-danger"
                type="button"
                aria-disabled={isSending}
                onClick={() => void submit({}, async () => {
                  await logOutAll();
                  onLeave('已退出所有设备');
                }, explainProblem)}
              >
                退出所有设备
              </button>
            </div>
          )}

          {screen === 'delete' && !isDeleting && (
            <div className="screen">
              <p className="hint">
                昵称、头像、点赞、投稿记录、评论和回复会被删除，你的主评论下的所有回复也会删除。已收录图片会保留并解除署名。
                注销后不能再登录，以前的备份里可能还会留一段时间。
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
