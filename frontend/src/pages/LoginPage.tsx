import type { FormEvent } from 'react';
import { useLayoutEffect, useRef, useState } from 'react';
import { Link, useLocation, useNavigate, useSearchParams } from 'react-router-dom';
import type { LoginErrand } from '../components/LoginPrompt';
import { lastUserId, logIn, logOut, resetPassword, useAccount } from '../data/account';
import { explain, isError } from '../data/api';
import { likeAfterLogin } from '../data/pictures';
import { checkNewPassword, checkUserId, enterScreen, parseUserId } from '../features/auth/authValidation';
import { PasswordField, TextField } from '../features/auth/fields';
import { FrogCrowd, type FrogCrowdHandle } from '../features/auth/FrogCrowd';
import { RecoveryCard } from '../features/auth/RecoveryCard';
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

  const { valueOf, field, passwordField, isSending, isPasswordShown, submit, forgetSecrets } = useAuthForm(
    { 'user-id': String(lastUserId() ?? '') },
    () => frogsRef.current?.shakeHeads(),
  );
  const [nextCode, setNextCode] = useState(''); // 换好密码以后，接口给的新恢复码
  const userId = parseUserId(valueOf('user-id')) ?? 0;

  let screen: 'login' | 'welcome' | 'recovery' | 'new-code';
  if (isRecovery) screen = nextCode ? 'new-code' : 'recovery';
  else screen = account ? 'welcome' : 'login';

  const lastScreenRef = useRef(screen);
  // 登录和找回密码共用密码框，在新画面绘制前清空旧值并恢复隐藏。
  useLayoutEffect(() => {
    document.title = '奶蛙档案馆 — ' + (isRecovery ? '找回密码' : '登录');
    if (lastScreenRef.current === screen) return; // 刚打开页面，没有换画面
    lastScreenRef.current = screen;
    forgetSecrets();
    if (screen !== 'new-code') setNextCode('');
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
    else navigate('/explore');
  }

  function explainProblem(error: unknown): Problems {
    if (isError(error, 'INVALID_CREDENTIALS')) return { password: 'ID 或密码不对' };
    if (isError(error, 'INVALID_RECOVERY')) return { 'recovery-code': 'ID 或恢复码不对' };
    return { password: explain(error) };
  }

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const password = valueOf('password');
    const problems = { 'user-id': checkUserId(valueOf('user-id')) };

    if (screen === 'login') {
      const found = { ...problems, password: password ? '' : '请填写密码' };
      const send = async () => {
        await logIn(userId, password);
        if (errand?.like !== undefined) void likeAfterLogin(errand.like);
      };
      void submit(found, send, explainProblem);
    }
    if (screen === 'recovery') {
      const code = valueOf('recovery-code').trim();
      const found = { ...problems, 'recovery-code': code ? '' : '请填写恢复码', password: checkNewPassword(password) };
      void submit(found, async () => setNextCode(await resetPassword(userId, code, password)), explainProblem);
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

      <form className="middle" noValidate onSubmit={handleSubmit}>
        {(screen === 'login' || screen === 'recovery') && (
          <div key={screen} className="fields" data-screen={screen}>
            <h1 className="big" tabIndex={-1}>
              {isRecovery ? '找回密码' : '登录'}
            </h1>

            <TextField
              {...field('user-id')}
              label="用户 ID"
              inputMode="numeric"
              autoComplete="username"
              placeholder="昵称后面的数字，例如 12"
            />
            {isRecovery && (
              <TextField
                {...field('recovery-code')}
                label="恢复码"
                autoComplete="off"
                placeholder="注册时存下来的，NAIWA- 开头"
              />
            )}
            {isRecovery ? (
              <PasswordField
                {...passwordField()}
                label="新密码"
                autoComplete="new-password"
                placeholder="换个新的，6 到 15 位"
              />
            ) : (
              <PasswordField
                {...passwordField()}
                label="密码"
                autoComplete="current-password"
                placeholder="填个密码，奶娃看不见~"
              />
            )}

            <button className="pill" type="submit" aria-disabled={isSending} aria-busy={isSending}>
              {isRecovery ? (isSending ? '正在换…' : '换密码') : isSending ? '正在登录…' : '登录'}
            </button>

            <div className="links body-md">
              {isRecovery ? (
                <button type="button" onClick={returnToLogin}>
                  想起来了，去登录
                </button>
              ) : (
                <>
                  <Link to="/signup" state={errand && { ...errand, steps: errand.steps + 1 }}>
                    还没有账号？去注册
                  </Link>
                  <Link to="?recover" state={{ ...errand, isFromLogin: true }}>
                    忘记密码？
                  </Link>
                </>
              )}
            </div>

            {!isRecovery && (
              <>
                <p className="skip-divider body-md">不登录也能看全部奶蛙</p>
                <button className="pill solid" type="button" onClick={leave}>
                  先逛逛
                </button>
              </>
            )}
          </div>
        )}

        {screen === 'new-code' && (
          <div key={screen} className="fields">
            <h1 className="big" tabIndex={-1}>
              换好了
            </h1>
            <p className="note">旧的恢复码不能用了，这是新的。所有设备都要用新密码重新登录。</p>
            <RecoveryCard userId={userId} code={nextCode} />
          </div>
        )}

        {screen === 'welcome' && (
          <div key={screen} className="hello" role="status">
            <h1 className="big" tabIndex={-1}>
              欢迎回来
            </h1>
            <p className="note">{account?.username}，奶蛙们都在等你。</p>
          </div>
        )}

        {/* 填表单时里面是空的，但手机上仍要在底部留出位置 */}
        <div className="enter">
          {screen === 'welcome' && (
            <>
              <button className="pill solid" type="button" onClick={leave}>
                {errand ? '回去接着看' : '进入档案馆'}
              </button>
              <div className="links body-md">
                <button type="button" onClick={() => void logOut()}>
                  换一个账号
                </button>
              </div>
            </>
          )}
          {screen === 'new-code' && (
            <button className="pill" type="button" onClick={returnToLogin}>
              存好了，去登录
            </button>
          )}
        </div>
      </form>
    </main>
  );
}
