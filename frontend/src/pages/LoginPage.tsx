import type { FormEvent } from 'react';
import { useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { switchVisitor } from '../data/visitor';
import { checkAccount, enterScreen } from '../features/auth/authValidation';
import { FrogCrowd, type FrogCrowdHandle } from '../features/auth/FrogCrowd';

// lost 是找回密码，sent 是找回密码的消息已经发送
type LoginScreen = 'login' | 'lost' | 'welcome' | 'sent';

export function LoginPage() {
  const stageRef = useRef<HTMLElement | null>(null);
  const frogsRef = useRef<FrogCrowdHandle | null>(null);

  const [screen, setScreen] = useState<LoginScreen>('login');
  const [account, setAccount] = useState('');
  const [password, setPassword] = useState('');
  const [problems, setProblems] = useState<{ account?: string; password?: string }>({});
  const [showPassword, setShowPassword] = useState(false);

  const isRecovery = screen === 'lost' || screen === 'sent';
  const isForm = screen === 'login' || screen === 'lost';

  useEffect(() => {
    document.title = '奶蛙档案馆 — ' + (isRecovery ? '找回密码' : '登录');
  }, [isRecovery]);

  // 密码和提示不带到下一个画面，手机号或邮箱留着
  function transitionTo(next: LoginScreen) {
    setScreen(next);
    setPassword('');
    setProblems({});
    setShowPassword(false);
    requestAnimationFrame(() => {
      enterScreen();
      frogsRef.current?.lookAgain();
    });
  }

  // 只检查有没有填好，不发送也不保存。填什么都会登录示例账号奶蛙君。接入 API 时在这里提交
  function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextProblems: { account?: string; password?: string } = {};
    const accountProblem = checkAccount(account);
    if (accountProblem) nextProblems.account = accountProblem;
    if (screen === 'login' && !password) nextProblems.password = '请填写密码';

    const firstWrong = (['account', 'password'] as const).find((name) => nextProblems[name]);
    if (firstWrong) {
      setProblems(nextProblems);
      frogsRef.current?.shakeHeads();
      document.getElementById(firstWrong)?.focus();
      return;
    }

    if (screen === 'login') switchVisitor('demo');
    transitionTo(screen === 'login' ? 'welcome' : 'sent');
  }

  return (
    <main
      ref={stageRef}
      className="stage page-auth"
      data-form={isForm}
      data-welcome={screen === 'welcome'}
      data-peek={showPassword}
    >
      <FrogCrowd ref={frogsRef} stageRef={stageRef} />

      <form className="middle" noValidate onSubmit={handleSubmit}>
        {isForm && (
          <div className="fields pop">
            <h1 className="big" tabIndex={-1}>
              {screen === 'lost' ? '找回密码' : '登录'}
            </h1>

            <div>
              <label className="label-lg" htmlFor="account">
                手机号或邮箱
              </label>
              <input
                className="field"
                id="account"
                type="text"
                autoComplete="username"
                autoCapitalize="off"
                spellCheck={false}
                placeholder="你的手机号或邮箱"
                aria-describedby="account-problem"
                aria-invalid={!!problems.account}
                value={account}
                onChange={(event) => {
                  setAccount(event.target.value);
                  setProblems((prev) => ({ ...prev, account: '' }));
                }}
              />
              <p className="problem" id="account-problem" role="alert">
                {problems.account || ''}
              </p>
            </div>

            {screen === 'login' && (
              <div>
                <label className="label-lg" htmlFor="password">
                  密码
                </label>
                <div className="password">
                  <input
                    className="field"
                    id="password"
                    type={showPassword ? 'text' : 'password'}
                    autoComplete="current-password"
                    autoCapitalize="off"
                    spellCheck={false}
                    placeholder="填个密码，奶娃看不见~"
                    aria-describedby="password-problem"
                    aria-invalid={!!problems.password}
                    value={password}
                    onChange={(event) => {
                      setPassword(event.target.value);
                      setProblems((prev) => ({ ...prev, password: '' }));
                    }}
                  />
                  <button
                    type="button"
                    aria-label={showPassword ? '隐藏密码' : '显示密码'}
                    aria-pressed={showPassword}
                    // 点按钮时，光标留在密码框里
                    onMouseDown={(event) => event.preventDefault()}
                    onClick={() => setShowPassword((prev) => !prev)}
                  >
                    {showPassword ? (
                      <svg viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M2.5 12S6 5.5 12 5.5 21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z" />
                      </svg>
                    ) : (
                      <svg viewBox="0 0 24 24" aria-hidden="true">
                        <path d="M3 10c2 3 5.2 5 9 5s7-2 9-5M5.5 13.2L3.8 15.6M9.5 14.8L8.7 17.7M14.5 14.8l.8 2.9M18.5 13.2l1.7 2.4" />
                      </svg>
                    )}
                  </button>
                </div>
                <p className="problem" id="password-problem" role="alert">
                  {problems.password || ''}
                </p>
              </div>
            )}

            <button className="pill" type="submit">
              {screen === 'lost' ? '发送' : '登录'}
            </button>

            <div className="links body-md">
              {screen === 'login' ? (
                <>
                  <Link to="/signup">还没有账号？去注册</Link>
                  <button type="button" onClick={() => transitionTo('lost')}>
                    忘记密码？
                  </button>
                </>
              ) : (
                <button type="button" onClick={() => transitionTo('login')}>
                  想起来了，去登录
                </button>
              )}
            </div>
          </div>
        )}

        {screen === 'welcome' && (
          <div className="hello pop" role="status">
            <h1 className="big" tabIndex={-1}>
              欢迎回来
            </h1>
            <p className="note">奶蛙们都在等你。</p>
          </div>
        )}

        {screen === 'sent' && (
          <div className="hello pop" role="status">
            <h1 className="big" tabIndex={-1}>
              已发送
            </h1>
            <p className="note">去看看短信或邮箱，按提示换个新密码。</p>
          </div>
        )}

        {/* 填表单时里面是空的，但手机上仍要在底部留出位置 */}
        <div className="enter">
          {screen === 'welcome' && (
            <Link className="pill" to="/explore">
              进入档案馆
            </Link>
          )}
          {screen === 'sent' && (
            <button className="pill" type="button" onClick={() => transitionTo('login')}>
              返回登录
            </button>
          )}
        </div>
      </form>
    </main>
  );
}
