// 动态：近 12 周谁来过，做了什么。可以看所有人，也可以只看一个人。
import { EmptyPanel } from '../components/EmptyPanel';
import { useRef } from 'react';
import { flushSync } from 'react-dom';
import { useSearchParams } from 'react-router-dom';
import { Avatar } from '../components/Avatar';
import { PageData } from '../components/PageData';
import type { User } from '../data/api';
import { api } from '../data/api';
import { readLibrary } from '../data/library';
import { activityName } from '../data/status';
import type { DayAction, Period } from '../features/activity/activity';
import {
  ALL_DAYS,
  clock,
  dayOf,
  isoDate,
  KINDS,
  longDate,
  minuteOf,
  periodsUntil,
  slotOf,
  withDay,
} from '../features/activity/activity';
import { Calendar } from '../features/activity/Calendar';
import { DayTimeline } from '../features/activity/DayTimeline';
import { HeatMap } from '../features/activity/HeatMap';
import { HourChart } from '../features/activity/HourChart';
import { KindChart } from '../features/activity/KindChart';
import { Newest } from '../features/activity/Newest';
import { PeopleStrip } from '../features/activity/PeopleStrip';
import { SeriesBars } from '../features/activity/SeriesBars';
import { useTitle } from '../hooks';
import { useCollectionMotion } from '../useCollectionMotion';

interface ActivityData {
  readonly today: number;
  /** 先注册的在前面 */
  readonly users: readonly User[];
  /** 近 12 周的，新的在最后 */
  readonly actions: readonly DayAction[];
}

async function readActivity(): Promise<ActivityData> {
  // readLibrary 不返回什么，它读好的图片在 data/library.ts 里
  const [users, actions] = await Promise.all([api.users(), api.activity(), readLibrary()]);
  const today = dayOf(new Date());
  const ids = new Set(users.map(({ id }) => id));
  return {
    today,
    users: [...users].sort((a, b) => a.id - b.id),
    // 读的时候可能刚好有人注册，或者刚好过了零点
    actions: actions.map(withDay).filter(({ user, day }) => ids.has(user) && day > today - ALL_DAYS && day <= today),
  };
}

/** 最后一次来是登录，或者做了什么。注册不算登录，所以有的人两样都没有 */
function lastVisitOf(user: User, own: readonly DayAction[]): Date | null {
  const times = [user.last_login_at, own[own.length - 1]?.at].flatMap((time) => (time ? [Date.parse(time)] : []));
  return times.length > 0 ? new Date(Math.max(...times)) : null;
}

export function ActivityPage() {
  useTitle(activityName.use());
  return <PageData read={readActivity} skeleton="activity">{(data) => <Activity {...data} />}</PageData>;
}

function Activity({ today, users, actions }: ActivityData) {
  const [params, setParams] = useSearchParams();
  const name = activityName.use();
  const chosenRef = useRef<HTMLButtonElement>(null);
  const periods = periodsUntil(today);
  const period = periods.find(({ days }) => String(days) === params.get('span')) ?? periods[1];
  const user = users.find(({ id }) => String(id) === params.get('user')) ?? null;
  const activityRef = useCollectionMotion('.cols .now, .cols .series > li', user ? `${user.id}/${period.days}` : null);
  const own = user ? actions.filter((action) => action.user === user.id) : actions;
  const recent = own.filter(({ day }) => day >= period.first);
  const days = [...new Set(own.map(({ day }) => day))]; // 来过的日子，从早到晚
  const day = days.find((entry) => isoDate(entry) === params.get('day')) ?? days[days.length - 1];
  const visit = user && lastVisitOf(user, own);
  // 图库现在只记点赞。以后记了别的，这里就会多出来
  const kinds = KINDS.filter(({ kind }) => kind === 'like' || actions.some((action) => action.kind === kind));

  /** 选了什么都写在地址里，刷新以后还在。不留历史，所以按返回是离开这个页面 */
  function show(nextUser: User | null, nextDay?: number, nextPeriod = period) {
    const address = new URLSearchParams();
    if (nextUser) address.set('user', String(nextUser.id));
    if (nextUser && nextDay !== undefined) address.set('day', isoDate(nextDay));
    if (nextPeriod !== periods[1]) address.set('span', String(nextPeriod.days));
    setParams(address, { replace: true });
  }
  /** 从图表里打开一个人。按过的那一格已经不在了，所以焦点交给最上面的这个人，页面也回到那里 */
  function open(nextUser: User, nextDay?: number) {
    flushSync(() => show(nextUser, nextDay));
    chosenRef.current?.focus();
  }
  function showLastDayIn(slot: number) {
    const last = days.filter((entry) => slotOf(period, entry) === slot).pop();
    if (last !== undefined) show(user, last);
  }

  if (!users.length) {
    return (
      <main className="page page-activity" ref={activityRef}>
        <div className="tools"><h1 className="title-large">{name}</h1></div>
        <EmptyPanel kind="activity">{name === '点赞动态' ? '还没有人点赞' : '还没有动态'}</EmptyPanel>
      </main>
    );
  }

  return (
    <main className="page page-activity" ref={activityRef}>
      <div className="top">
        <h1 className="title-large">{name}</h1>
        <div className="tabs" role="tablist" aria-label="看多久">
          {periods.map((entry) => (
            <button
              key={entry.days}
              type="button"
              role="tab"
              aria-selected={entry === period}
              onClick={() => show(user, day, entry)}
            >
              {entry.name}
            </button>
          ))}
        </div>
      </div>

      {users.length > 0 && <PeopleStrip users={users} chosen={user} chosenRef={chosenRef} onChoose={(next) => show(next)} />}
      {user && <Person user={user} visit={visit} today={today} />}

      {recent.length === 0 && <Nothing user={user} visit={visit} period={period} />}
      {recent.length > 0 && (
        <div className="cols">
          <KindChart
            key={period.days}
            actions={recent}
            kinds={kinds}
            period={period}
            onPick={user ? showLastDayIn : undefined}
          />
          {user ? (
            <SeriesBars actions={recent} />
          ) : (
            <Newest actions={recent} users={users} today={today} onOpen={open} />
          )}
        </div>
      )}
      {recent.length > 0 && user && (
        <>
          <DayTimeline actions={own} kinds={kinds} days={days} day={day} onShow={(next) => show(user, next)} />
          <div className="halves">
            <Calendar actions={own} today={today} day={day} onShow={(next) => show(user, next)} />
            <HourChart title="几点来" actions={recent} />
          </div>
        </>
      )}
      {recent.length > 0 && !user && (
        <>
          <HeatMap key={period.days} actions={recent} users={users} period={period} onOpen={open} />
          <HourChart title="几点最热闹" actions={recent} />
          <details className="activity-series">
            <summary>查看合集统计</summary>
            <SeriesBars actions={recent} />
          </details>
        </>
      )}
    </main>
  );
}

interface PersonProps {
  readonly user: User;
  /** 最后一次来，null 是还没有登录过 */
  readonly visit: Date | null;
  readonly today: number;
}

function Person({ user, visit, today }: PersonProps) {
  return (
    <div className="person">
      <Avatar user={user} />
      <div>
        <h2 className="title">{user.username}</h2>
        <p className="muted number">
          {visit === null && '还没有登录过'}
          {visit !== null && (dayOf(visit) === today ? `今天 ${clock(minuteOf(visit))}` : longDate(dayOf(visit)))}
          {visit !== null && ' 来过'}
        </p>
      </div>
    </div>
  );
}

interface NothingProps {
  readonly user: User | null;
  readonly visit: Date | null;
  readonly period: Period;
}

/** 这段时间里什么也没有 */
function Nothing({ user, visit, period }: NothingProps) {
  const name = activityName.use();
  if (!user) {
    return (
      <section className="empty">
        <h2 className="title-large">
          近 {period.name}没有{name}
        </h2>
      </section>
    );
  }
  const isAway = visit !== null && dayOf(visit) < period.first;
  return (
    <section className="gone">
      <Avatar user={user} />
      <h2 className="title">{visit === null ? '还没有登录过' : `近 ${period.name}没有${isAway ? '来过' : name}`}</h2>
    </section>
  );
}
