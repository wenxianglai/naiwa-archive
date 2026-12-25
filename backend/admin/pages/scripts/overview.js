// 概览：等审核的图片、近 14 天的图表、馆里现在、最受欢迎和最近变动。
import { api, imageOf, waitingImageOf } from './api.js';
import { copy } from './dom.js';
import { codeOf, count, timeOf } from './format.js';
import { start } from './shell.js';

/* ---------- 等审核 ---------- */

function showWaiting(inbox) {
  const waiting = inbox.pictures.filter((entry) => entry.state === 'waiting');
  document.getElementById('waiting-some').hidden = waiting.length === 0;
  document.getElementById('waiting-none').hidden = waiting.length > 0;
  if (waiting.length === 0) {
    document.getElementById('waiting-folder').textContent =
      `新图片放进 ${inbox.folder} 文件夹，就会出现在这里。`;
    return;
  }
  document.getElementById('waiting-heading').textContent = `${count(waiting.length)} 张图片在等审核`;
  const strip = document.getElementById('waiting-strip');
  strip.replaceChildren(...waiting.slice(0, 8).map((entry) => {
    const parts = copy('waiting-item');
    parts.root.href = `review.html#${entry.digest}`;
    parts.root.setAttribute('aria-label', `审核 ${entry.name}${entry.similar ? '，可能重复' : ''}`);
    parts.image.src = waitingImageOf(entry.digest);
    parts.badge.hidden = !entry.similar;
    return parts.root;
  }));
}

/* ---------- 近 14 天的图表 ---------- */

const METRICS = [
  { key: 'likes', unit: '个赞' },
  { key: 'pictures', unit: '张图片' },
  { key: 'users', unit: '个新用户' },
];
for (const entry of METRICS) entry.tab = document.querySelector(`[data-metric="${entry.key}"]`);

const axisZero = document.getElementById('axis-zero');
const axisMid = document.getElementById('axis-mid');
const axisTopLabel = document.getElementById('axis-top');
const plot = document.getElementById('chart-plot');
const dayList = document.getElementById('chart-days');
const chartTotal = document.getElementById('chart-total');

let days = []; // /overview 的 days，固定 14 条，今天在最后
let bars = []; // 和 days 一一对应，buildBars() 建出来以后才有
let metric = METRICS[0];
let hovered = null; // 鼠标或键盘停在哪根柱子上，null 表示用今天

/** 坐标轴最高的格。0、一半和最高都是整数，最高那天的柱子也不会超过它 */
function axisTop(highest) {
  return Math.max(2, Math.ceil(highest / 2) * 2);
}

/** 'YYYY-MM-DD' 的月和日，不经过 Date 的时区换算 */
function dateParts(isoDate) {
  const [, month, day] = isoDate.split('-');
  return { month: Number(month), day: Number(day) };
}

/** 柱子和下面的日期，按 days 建一次；轴上的刻度和两条线位置固定，写在 overview.css 里 */
function buildBars() {
  plot.append(...days.map(() => copy('bar-item').root));
  dayList.append(...days.map(() => copy('day-label').root));
  bars = [...plot.querySelectorAll('.bar')];

  bars.forEach((bar, i) => {
    const hover = () => {
      hovered = i;
      drawChart();
    };
    bar.addEventListener('mouseenter', hover);
    bar.addEventListener('focus', hover);
  });

  plot.addEventListener('mouseleave', () => {
    hovered = null;
    drawChart();
  });

  // 键盘焦点整个离开图表时，也回到显示今天
  plot.addEventListener('focusout', (event) => {
    if (!plot.contains(event.relatedTarget)) {
      hovered = null;
      drawChart();
    }
  });

  [...dayList.children].forEach((span, i) => {
    span.textContent = dateParts(days[i].date).day;
  });
}

function drawChart() {
  const values = days.map((day) => day[metric.key]);
  const highest = Math.max(0, ...values);
  const top = axisTop(highest);
  const mid = top / 2;

  axisZero.textContent = count(0);
  axisMid.textContent = count(mid);
  axisTopLabel.textContent = count(top);

  const shown = hovered ?? days.length - 1;
  bars.forEach((bar, i) => {
    const value = values[i];
    const fraction = value / top;
    const { month, day } = dateParts(days[i].date);
    const on = i === shown;
    bar.dataset.on = on;
    // 读屏幕的人听到的是“12 月 24 日”，不是把 12.24 当成小数来念
    bar.setAttribute('aria-label', `${month} 月 ${day} 日，${count(value)} ${metric.unit}`);
    bar.querySelector('.bar__fill').style.setProperty('height', `${fraction * 100}%`);
    const tip = bar.querySelector('.bar__tip');
    tip.hidden = !on;
    if (on) {
      tip.textContent = count(value);
      tip.style.setProperty('bottom', `${fraction * 100}%`);
    }
  });

  chartTotal.textContent = `近 14 天 ${count(values.reduce((sum, value) => sum + value, 0))}`;
}

function selectMetric(next) {
  metric = next;
  hovered = null;
  for (const entry of METRICS) entry.tab.setAttribute('aria-selected', String(entry === metric));
  drawChart();
}

for (const entry of METRICS) entry.tab.addEventListener('click', () => selectMetric(entry));

/* ---------- 馆里现在 ---------- */

function fillFact(key, total, addition, when) {
  document.getElementById(`fact-${key}`).textContent = count(total);
  const add = document.getElementById(`fact-${key}-add`);
  add.hidden = addition === 0;
  add.textContent = `${when} +${count(addition)}`;
}

function showFacts(overview) {
  const today = overview.days.at(-1);
  fillFact('pictures', overview.totals.pictures, today.pictures, '今天');
  fillFact('likes', overview.totals.likes, today.likes, '今天');
  fillFact('users', overview.totals.users, overview.users_this_month, '本月');
}

/* ---------- 最受欢迎、最近变动 ---------- */

function showPopular(popular) {
  const list = document.getElementById('popular');
  document.getElementById('popular-empty').hidden = popular.length > 0;
  list.hidden = popular.length === 0;
  list.replaceChildren(...popular.map((picture, i) => {
    const parts = copy('popular-row');
    const code = codeOf(picture.id);
    parts.link.href = `pictures.html#${code}`;
    parts.rank.textContent = i + 1;
    parts.image.src = imageOf(picture.id);
    parts.name.textContent = code;
    parts.likes.textContent = `${count(picture.likes)} 点赞`;
    return parts.root;
  }));
}

function showChanges(changes) {
  const list = document.getElementById('changes');
  document.getElementById('changes-empty').hidden = changes.length > 0;
  list.hidden = changes.length === 0;
  list.replaceChildren(...changes.map((change) => {
    const parts = copy('change-row');
    const code = codeOf(change.id);
    parts.link.href = `pictures.html#${code}`;
    parts.image.src = imageOf(change.id);
    parts.verb.textContent = change.action === 'added' ? '收录了' : '下架了';
    parts.code.textContent = code;
    parts.time.textContent = timeOf(change.at);
    return parts.root;
  }));
}

start(async () => {
  const [inbox, overview] = await Promise.all([api.inbox(), api.overview()]);
  showWaiting(inbox);
  days = overview.days;
  buildBars();
  selectMetric(METRICS[0]);
  showFacts(overview);
  showPopular(overview.popular);
  showChanges(overview.changes);
});
