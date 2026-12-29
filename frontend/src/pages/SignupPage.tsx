import type { FormEvent } from 'react';
import { useEffect, useRef, useState } from 'react';
import { Link, Navigate, useLocation, useNavigate } from 'react-router-dom';
import type { LoginErrand } from '../components/LoginPrompt';
import { signUp, useAccount } from '../data/account';
import { explain, isError } from '../data/api';
import { likeAfterLogin } from '../data/pictures';
import { AccountFields } from '../features/auth/AccountFields';
import { checkLoginName, checkNewPassword, enterScreen, newPasswordHint } from '../features/auth/authValidation';
import { PasswordField, TextField } from '../features/auth/fields';
import { FrogCrowd, type FrogCrowdHandle } from '../features/auth/FrogCrowd';
import type { RecoveryDetails } from '../features/auth/recoveryText';
import { RecoveryCard } from '../features/auth/RecoveryCard';
import { useAuthForm } from '../features/auth/useAuthForm';

export function SignupPage() {
  const stageRef = useRef<HTMLElement | null>(null);
  const frogsRef = useRef<FrogCrowdHandle | null>(null);

  const account = useAccount();
  const navigate = useNavigate();
  // 从点赞或者评论来的，注册以后替他点上赞（评论没有要点的图片），再回到原来的页面
  const errand = useLocation().state as LoginErrand | null;

  const { valueOf, field, passwordField, isSending, isPasswordShown, submit, forgetSecrets } = useAuthForm(
    {},
    () => frogsRef.current?.shakeHeads(),
  );
  const [backup, setBackup] = useState<RecoveryDetails | null>(null);

  useEffect(() => {
    document.title = '奶蛙档案馆 — 注册';
  }, []);

  useEffect(() => {
    if (!backup) return;
    forgetSecrets();
    enterScreen();
    frogsRef.current?.lookAgain();
  }, [backup]);

  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const username = valueOf('login-name').trim();
    const password = valueOf('password');
    void submit(
      { 'login-name': checkLoginName(username), password: checkNewPassword(password) },
      async () => {
        setBackup(await signUp({ username, login_name: username, password }));
        if (errand?.like !== undefined) void likeAfterLogin(errand.like);
      },
      (error) => isError(error, 'LOGIN_NAME_TAKEN') ? { 'login-name': explain(error) } : { password: explain(error) },
    );
  }

  // 已经登录的人不用再注册。刚注册好时先把恢复码给他看
  if (!isSending && account && account.id !== backup?.userId) return <Navigate to="/profile" replace />;

  if (backup && !account) return <Navigate to="/login" replace />;

  return (
    <main
      ref={stageRef}
      className="stage page-auth"
      data-form={true}
      data-welcome={!!backup}
      data-peek={isPasswordShown}
    >
      <FrogCrowd ref={frogsRef} stageRef={stageRef} />

      <div className="middle">
        {!backup ? (
          <form className="fields" data-screen="signup" noValidate onSubmit={handleSubmit}>
            <header className="auth-heading">
              <h1 className="big" tabIndex={-1}>注册</h1>
            </header>

            <AccountFields waiting={account === undefined} signup>
              <TextField
                {...field('login-name')}
                label="用户名"
                autoComplete="username"
                placeholder="输入用户名"
              />
              <PasswordField
                {...passwordField()}
                label="设置密码"
                autoComplete="new-password"
                placeholder="输入密码"
                hint={valueOf('password') ? newPasswordHint(valueOf('password')) : undefined}
              />

              <button className="pill solid" type="submit" aria-disabled={isSending} aria-busy={isSending}>
                {isSending ? '正在注册…' : '注册并登录'}
              </button>
            </AccountFields>
            <p className="auth-switch">
              已有账号？<Link to="/login" state={errand && { ...errand, steps: errand.steps + 1 }}>去登录</Link>
            </p>
          </form>
        ) : (
          <div className="fields">
            <header className="auth-heading">
              <h1 className="big" tabIndex={-1}>注册成功</h1>
              <p>你已登录。下次用用户名和密码登录。</p>
            </header>
            <RecoveryCard
              {...backup}
              continueLabel={errand ? '回去接着看' : '去我的主页'}
              onContinue={() => errand ? navigate(-errand.steps) : navigate('/profile', { replace: true })}
            />
          </div>
        )}
      </div>
    </main>
  );
}
