/* Studio view: a recording-friendly full-screen layout. It rearranges the existing roster, timeline
   and monitor, and adds an ops console that prints recorded events. Nothing here is simulated. */
import { $, el } from './util.js';
import { state, on } from './store.js';
import { videoLayout } from './model.js';
import { colorFor, badge } from './agents.js';
import { setMode } from './preview.js';

const MAX_LINES = 400;
const FORMATS = { '9:16': 9 / 16, '16:9': 16 / 9, '1:1': 1, '4:5': 4 / 5 };
let active = false;
let count = 0;
let progressLine = null;
let idleWasOpen = false;
let showSide = () => {};

export const isActive = () => active;

/* ---------------------------------------------------------------- console */

const span = (cls, text) => el(`span.${cls}`, { text });
const clip = (s, n = 60) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

/** Compact one-line JSON as coloured spans. Long strings and lists are shortened, never altered otherwise. */
function json(value, out = []) {
  if (Array.isArray(value)) {
    out.push(span('j-p', '['));
    value.slice(0, 4).forEach((v, i) => { if (i) out.push(span('j-p', ',')); json(v, out); });
    if (value.length > 4) out.push(span('j-p', `,…+${value.length - 4}`));
    out.push(span('j-p', ']'));
  } else if (value && typeof value === 'object') {
    out.push(span('j-p', '{'));
    Object.entries(value).forEach(([k, v], i) => {
      if (i) out.push(span('j-p', ','));
      out.push(span('j-k', JSON.stringify(k)), span('j-p', ':'));
      json(v, out);
    });
    out.push(span('j-p', '}'));
  } else if (typeof value === 'string') out.push(span('j-s', JSON.stringify(clip(value))));
  else out.push(span(typeof value === 'number' ? 'j-n' : 'j-b', String(value)));
  return out;
}

const agentName = (ev) => String(ev.agent === 'main' ? 'director' : ev.agent || 'agent').replace(/^.*:/, '');

function head(ev) {
  const name = agentName(ev);
  const who = span('c-agent', name);
  who.style.setProperty('--agent', colorFor(name));
  const origin = badge(ev.origin);
  origin.style.setProperty('--agent', colorFor(name));
  return [el('time', { text: new Date((ev.time || 0) * 1000).toLocaleTimeString([], { hour12: false }) }), origin, who, span('c-act', ev.action)];
}

function body(ev) {
  if (ev.action === 'timeline.op' || ev.action === 'timeline.created') {
    return [ev.version ? span('c-ver', `v${ev.version}`) : null, el('code', {}, json(ev.op || {}))];
  }
  if (ev.action === 'segment.rendered') {
    return [span('c-ok', `segment ${(ev.index ?? 0) + 1} ready`), el('code', {}, json({ target: ev.target, file: ev.preview ? clip(ev.preview, 18) : null }))];
  }
  if (ev.tool) return [span('c-msg', String(ev.tool).replace(/^mcp__zimi__/, 'zimi.')), ev.args ? el('code', {}, json(ev.args)) : null];
  return [ev.message && ev.message !== ev.action ? span('c-msg', clip(ev.message, 160)) : null];
}

function paintProgress(line, ev) {
  const value = Math.max(0, Math.min(100, Math.round(ev.progress || 0)));
  const fill = el('i');
  fill.style.width = `${value}%`;
  line.replaceChildren(...head(ev), el('span.c-bar', { role: 'progressbar', 'aria-valuenow': String(value), 'aria-valuemin': '0', 'aria-valuemax': '100' }, fill),
    span('c-pct', `${value}%`), span('c-msg', ev.stage || ''));
}

function print(ev) {
  const list = $('consoleList');
  const atBottom = list.scrollHeight - list.scrollTop - list.clientHeight < 40;
  count += 1;
  if (ev.action === 'render.progress' && progressLine?.isConnected) {
    paintProgress(progressLine, ev);
    list.append(progressLine);
  } else {
    const line = el('li', { dataset: { origin: ev.origin, action: ev.action } });
    if (ev.action === 'render.progress') { paintProgress(line, ev); progressLine = line; }
    else line.append(...head(ev), ...body(ev).filter(Boolean));
    if (/fail|cancel|interrupt/.test(ev.action)) line.classList.add('bad');
    list.append(line);
    while (list.childElementCount > MAX_LINES) list.firstElementChild.remove();
  }
  if (ev.action === 'render.started' || ev.action === 'complete') progressLine = null;
  if (atBottom) list.scrollTop = list.scrollHeight;
  status();
}

function clear() {
  count = 0;
  progressLine = null;
  $('consoleList').replaceChildren();
  status();
}

function status() {
  const live = !!state.detail?.running;
  const tag = $('consoleState');
  tag.textContent = state.replaying ? 'REPLAY' : live ? 'LIVE' : state.job ? 'RECORDED' : 'NO PROJECT';
  tag.dataset.live = String(live);
  $('consoleCount').textContent = `${state.job ? `job ${state.job.slice(0, 6)} · ` : ''}${count} event${count === 1 ? '' : 's'}`;
  $('consoleEmpty').hidden = count > 0;
}

/* ---------------------------------------------------------------- monitor */

function play() {
  $('renderedVideo').play().catch(() => {}); // autoplay may be refused; the play button still works
}

/** Show the newest real render of the open project, if it has one. */
function showFinal(autoplay) {
  const d = state.detail;
  if (!active || !d || d.running || state.replaying) return;
  const video = [`${state.job}.mp4`, `${state.job}.preview.mp4`].find((n) => d.outputs?.includes(n));
  if (!video) return;
  setMode('rendered', { src: `/output/${video}?v=${Math.round(d.updated)}`, label: video.includes('.preview.') ? 'preview render' : 'full export', offset: 0 });
  if (autoplay) play();
}

function showSegment(ev) {
  if (!active || !ev.preview) return;
  const i = state.tl?.tracks.video.findIndex((x) => x.id === ev.target) ?? -1;
  const offset = i >= 0 ? videoLayout(state.tl)[i][0] : null;
  setMode('rendered', { src: `/api/segment/${state.job}/${encodeURIComponent(ev.preview)}`, label: `segment ${(ev.index ?? 0) + 1}`, offset });
  play();
}

/* ---------------------------------------------------------------- mode */

export function set(value) {
  if (value === active) return;
  if (value) showSide('agents');
  active = value;
  document.body.classList.toggle('studio', value);
  document.body.classList.remove('drawer-open');
  $('consolePanel').hidden = !value;
  const button = $('studioBtn');
  button.setAttribute('aria-pressed', String(value));
  button.querySelector('.lbl-full').textContent = value ? 'Exit studio' : 'Studio view';
  button.querySelector('.lbl-short').textContent = value ? 'Exit' : 'Studio';
  const idle = $('idleFold');
  if (value) { idleWasOpen = idle.open; idle.open = true; } else idle.open = idleWasOpen;
  const url = new URL(location.href);
  if (value) url.searchParams.set('view', 'studio'); else url.searchParams.delete('view');
  history.replaceState(null, '', url);
  if (value) { $('consoleList').scrollTop = $('consoleList').scrollHeight; showFinal(false); } else setMode('live');
}

export function init(options) {
  showSide = options.showSide;
  $('studioBtn').addEventListener('click', () => set(!active));
  on('record', print);
  on('recordclear', clear);
  on('opened', () => { status(); showFinal(false); });
  on('detail', () => { status(); showFinal(true); });
  on('replay', () => { status(); if (state.replaying && active) setMode('live'); });
  on('jobevent', (ev) => { if (ev.action === 'segment.rendered') showSegment(ev); });
  on('timeline', ({ tl }) => { document.body.style.setProperty('--ar', String(FORMATS[tl?.format] || FORMATS['9:16'])); });
  status();
  if (new URL(location.href).searchParams.get('view') === 'studio') set(true);
}
