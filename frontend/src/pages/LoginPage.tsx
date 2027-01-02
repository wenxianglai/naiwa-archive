import type { ClipboardEvent, FormEvent } from 'react';
import { useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import type { LoginErrand } from '../components/LoginPrompt';
import { lastLogin, logIn, logOut, resetPassword, useAccount } from '../data/account';
import { explain, isError } from '../data/api';
import { likeAfterLogin } from '../data/pictures';
import { AccountFields } from '../features/auth/AccountFields';
import { checkNewPassword, enterScreen, newPasswordHint, parseLogin } from '../features/auth/authValidation';
import { PasswordField, TextField } from '../features/auth/fields';
import { FrogCrowd, type FrogCrowdHandle } from '../features/auth/FrogCrowd';
import { RecoveryCard } from '../features/auth/RecoveryCard';
import { readRecoveryText, type RecoveryDetails } from '../features/auth/recoveryText';
import { type Problems, useAuthForm } from '../features/auth/useAuthForm';

// 登录和找回密码共用一个页面。找回密码的网址是 /login?recover，所以在那里返回，会回到登录
export function LoginPage() {
  const stageRef = useRef<HTMLElement | null>(null);
  const frogsRef = useRef<FrogCrowdHandle | null>(null);

  const account = useAccount();
  const navigate = useNavigate();
  const [searchParams] = useSearchParams();
  const isRecovery = searchParams.has('recover');
  // 从点赞或者评论来的，登录以后替他点上赞（评论没有要点的图片），再回到原来的页面
  const state = useLocation().state as (Partial<LoginErrand> & { isFromLogin?: boolean }) | null;
  const errand = state?.steps ? { like: state.like, steps: state.steps } : undefined;

  const [remembered] = useState(lastLogin);
  const { valueOf, field, passwordField, isSending, isPasswordShown, submit, forgetSecrets } = useAuthForm(
    { 'user-id': String(remembered ?? '') },
    () => frogsRef.current?.shakeHeads(),
  );
  const [backup, setBackup] = useState<RecoveryDetails | null>(null);
  const login = parseLogin(valueOf('user-id'));
  const accountHint = login !== null && login === remembered
    ? '已填入上次登录的账号，可以修改'
    : '也可以粘贴带用户 ID 的昵称，例如小蛙#12';

  let screen: 'login' | 'welcome' | 'recovery' | 'new-code';
  if (isRecovery) screen = backup ? 'new-code' : 'recovery';
  else screen = account && !isSending ? 'welcome' : 'login';

  const lastScreenRef = useRef(screen);
  // 登录和找回密码共用密码框，在新画面绘制前清空旧值并恢复隐藏。
  useLayoutEffect(() => {
    document.title = '奶蛙档案馆 — ' + (isRecovery ? '找回密码' : '登录');
    if (lastScreenRef.current === screen) return; // 刚打开页面，没有换画面
    lastScreenRef.current = screen;
    forgetSecrets();
    if (screen !== 'new-code') setBackup(null);
    enterScreen();
    frogsRef.current?.lookAgain();
  }, [screen]);

  // 从登录过来的，就退回去。直接打开找回密码的网址时，前面没有登录，就换成它
  function returnToLogin() {
    if (state?.isFromLogin) navigate(-1);
    else navigate('/login', { replace: true });
  }

  function leave() {
    if (errand) navigate(-errand.steps);
    else navigate('/explore', { replace: true });
  }

  function explainProblem(error: unknown): Problems {
    if (isError(error, 'INVALID_CREDENTIALS')) return { password: '账号或密码不对，请检查后重试' };
    if (isError(error, 'INVALID_RECOVERY')) return { 'recovery-code': '账号或恢复码不对，请检查是否用的是最新的恢复码' };
    return { password: explain(error) };
  }

  function pasteBackup(event: ClipboardEvent<HTMLInputElement>) {
    const saved = readRecoveryText(event.clipboardData.getData('text'));
    if (!saved) return;
    event.preventDefault();
    if (isSending) return;
    field('user-id').onText(saved.loginName ?? String(saved.userId));
    if (isRecovery) field('recovery-code').onText(saved.code);
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const form = event.currentTarget;
    const password = valueOf('password');
    const problems = { 'user-id': login === null ? '请输入用户名或数字账号' : '' };

    if (screen === 'login') {
      const found = { ...problems, password: password ? '' : '请填写密码' };
      const send = async () => {
        if (login === null) return;
        await logIn(login, password);
        if (!form.isConnected) return;
        if (errand?.like !== undefined) void likeAfterLogin(errand.like);
        leave();
      };
      void submit(found, send, explainProblem);
    }
    if (screen === 'recovery') {
      const code = valueOf('recovery-code').trim();
      const found = { ...problems, 'recovery-code': code ? '' : '请填写恢复码', password: checkNewPassword(password) };
      void submit(found, async () => {
        if (login === null) return;
        const next = await resetPassword(login, code, password);
        if (!form.isConnected) return;
        field('user-id').onText(next.loginName ?? String(next.userId));
        setBackup(next);
      }, explainProblem);
    }
  }

  return (
    <main
      ref={stageRef}
      className="stage page-auth"
      data-form={screen !== 'welcome'}
      data-welcome={screen === 'welcome'}
      data-peek={isPasswordShown}
    >
      <FrogCrowd ref={frogsRef} stageRef={stageRef} />

      <div className="middle">
        {(screen === 'login' || screen === 'recovery') && (
          <form key={screen} className="fields" data-screen={screen} noValidate onSubmit={handleSubmit}>
            <header className="auth-heading">
              <h1 className="big" tabIndex={-1}>{isRecovery ? '找回密码' : '登录'}</h1>
              {isRecovery && (
                <p>用最近一次保存的恢复码设置新密码。</p>
              )}
            </header>

            <AccountFields waiting={account === undefined && !isRecovery}>
              <TextField
                {...field('user-id')}
                label={isRecovery ? '用户名或数字账号' : '用户名'}
                autoComplete="username"
                placeholder={isRecovery ? '输入用户名或数字账号' : '输入用户名'}
                hint={isRecovery ? undefined : accountHint}
                readOnly={isSending}
                onPaste={pasteBackup}
              />
              {isRecovery ? (
                <>
                  <TextField
                    {...field('recovery-code')}
                    label="恢复码"
                    autoComplete="off"
                    placeholder="粘贴 NAIWA- 开头的恢复码"
                    hint="也可以粘贴整份备份，自动填入账号和恢复码"
                    readOnly={isSending}
                    onPaste={pasteBackup}
                  />
                  <PasswordField
                    {...passwordField()}
                    label="新密码"
                    autoComplete="new-password"
                    placeholder="输入新密码"
                    hint={newPasswordHint(valueOf('password'))}
                  />
                </>
              ) : (
                <PasswordField
                  {...passwordField()}
                  label="密码"
                  autoComplete="current-password"
                  placeholder="输入密码"
                />
              )}

              <button className="pill solid" type="submit" aria-disabled={isSending} aria-busy={isSending}>
                {isRecovery ? (isSending ? '正在重置…' : '重置密码') : isSending ? '正在登录…' : '登录'}
              </button>
            </AccountFields>
            <div className="links body-md">
              {isRecovery ? (
                <button type="button" onClick={returnToLogin}>返回登录</button>
              ) : (
                <Link to="?recover" state={{ ...errand, isFromLogin: true }}>忘记密码？</Link>
              )}
            </div>
            {!isRecovery && (
              <p className="auth-switch">
                还没有账号？<Link to="/signup" state={errand && { ...errand, steps: errand.steps + 1 }}>去注册</Link>
              </p>
            )}
          </form>
        )}

        {screen === 'new-code' && backup && (
          <div className="fields">
            <header className="auth-heading">
              <h1 className="big" tabIndex={-1}>密码已重置</h1>
              <p>旧恢复码已失效，请保存下面的新恢复码。</p>
            </header>
            <RecoveryCard {...backup} continueLabel="去登录" onContinue={returnToLogin} />
          </div>
        )}

        {screen === 'welcome' && (
          <>
            <div className="hello" role="status">
              <h1 className="big" tabIndex={-1}>欢迎回来</h1>
              <p className="note">{account?.display_name} 已登录</p>
            </div>
            <div className="enter">
              <button className="pill solid" type="button" onClick={leave}>
                {errand ? '回去接着看' : '进入档案馆'}
              </button>
              <div className="links body-md">
                <button type="button" onClick={() => {
                  field('user-id').onText('');
                  void logOut();
                }}>换一个账号</button>
              </div>
            </div>
          </>
        )}
      </div>
    </main>
  );
}
