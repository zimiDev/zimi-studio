/* Agent presence, activity log, cursors and replay. Everything here is derived from recorded
   events; nothing is synthesised. Origins: claude (real agent), stage (pipeline), user, system. */
import { $, el, api, reducedMotion, fail } from './util.js';
import { applyOp, find, emptyTracks, videoLayout } from './model.js';
import { state, on, emit, setTimeline, select } from './store.js';
import { itemNode, junctionNode, laneFor, xOf } from './timeline.js';
import { showReticle, typeOverlay, setPlaying } from './preview.js';

export const COLORS = { director: '#68e0c6', research: '#90beff', trend: '#eab67f', scriptwriter: '#cd9bff', storyboard: '#f9a4c2', editor: '#80c6ff', visual: '#c6e796', motion: '#f1c46b', colorist: '#f5a08b', audio: '#a4dfd6', captions: '#e7d59a', qa: '#b4c3ff', renderer: '#71c4f7', copywriter: '#ffb3d9', brand: '#d0c4ff', operator: '#ffffff' };
/** What each agent does, in the words of a video team. Ids stay short in files and events. */
export const TITLES = { director: 'Creative Director', research: 'Footage Analyst', trend: 'Research Agent', scriptwriter: 'Scriptwriter', storyboard: 'Storyboard Artist', editor: 'Video Editor', visual: 'Framing and B-roll', motion: 'Motion Graphics Designer', colorist: 'Colorist', audio: 'Sound Engineer', captions: 'Caption Specialist', copywriter: 'Social Media Strategist', brand: 'Brand Manager', qa: 'Quality Assurance', renderer: 'Render Engineer', operator: 'You' };
export const titleOf = (name) => TITLES[name] || name;
const ORIGIN_LABEL = { claude: 'CLAUDE', stage: 'STAGE', user: 'YOU', system: 'SYSTEM' };
const TERMINAL_OK = new Set(['complete', 'job.complete']);
const TERMINAL_BAD = new Set(['failed', 'job.failed', 'cancelled', 'job.cancelled', 'job.interrupted']);

export const colorFor = (name) => COLORS[name] || `hsl(${[...name].reduce((n, c) => (n * 31 + c.charCodeAt(0)) % 360, 7)} 70% 76%)`;
export const badge = (origin) => el(`span.badge.o-${origin in ORIGIN_LABEL ? origin : 'system'}`, { text: ORIGIN_LABEL[origin] || 'SYSTEM' });

const agents = new Map();
const cursors = new Map();
let events = [];
const queue = [];
let busy = false;
let generation = 0;
let replay = null;

const shortName = (name) => String(name || 'agent').replace(/^.*[:]/, '');
const toolLabel = (tool) => String(tool || 'tool').replace(/^mcp__zimi__/, 'zimi · ').replaceAll('_', ' ');
const badgeText = (origin) => ORIGIN_LABEL[origin] || 'SYSTEM';

function describe(ev) {
  if (ev.message && !/^(PreToolUse|PostToolUse|Subagent|Session)/.test(ev.message)) return ev.message;
  if (ev.action === 'agent.started') return 'Agent started';
  if (ev.action === 'agent.finished') return 'Agent finished';
  if (ev.action === 'tool.started') return `Using ${toolLabel(ev.tool)}`;
  if (ev.action === 'tool.finished') return `Finished ${toolLabel(ev.tool)}`;
  if (ev.action === 'tool.failed') return `${toolLabel(ev.tool)} failed`;
  if (ev.action === 'session.started') return 'Claude session started';
  if (ev.action === 'session.finished') return 'Claude session ended';
  return ev.action;
}

function agentFor(ev) {
  const name = shortName(ev.agent === 'main' ? 'director' : ev.agent);
  let a = agents.get(name);
  if (!a) {
    a = { name, color: colorFor(name), origin: ev.origin, state: 'idle', action: '', history: [], running: new Set(), at: 0 };
    agents.set(name, a);
  }
  return a;
}

function updateRoster(ev, live) {
  if (ev.origin === 'system') {
    if (TERMINAL_OK.has(ev.action) || TERMINAL_BAD.has(ev.action)) settle(TERMINAL_BAD.has(ev.action) ? 'failed' : 'done');
    return null;
  }
  const a = agentFor(ev);
  a.origin = ev.origin;
  a.at = live ? performance.now() : 0;
  a.action = describe(ev);
  a.history.unshift({ time: ev.time, text: a.action, origin: ev.origin });
  a.history.length = Math.min(a.history.length, 6);
  const id = ev.agent_id || a.name;
  if (ev.action === 'agent.started') { a.running.add(id); a.state = 'working'; }
  else if (ev.action === 'agent.finished') { a.running.delete(id); if (!a.running.size) a.state = 'done'; }
  else if (ev.action === 'session.finished') settle('done', 'claude');
  else if (ev.action === 'tool.failed' || TERMINAL_BAD.has(ev.action)) a.state = 'failed';
  else if (TERMINAL_OK.has(ev.action)) a.state = 'done';
  else a.state = ev.origin === 'user' ? 'done' : 'working';
  if (TERMINAL_OK.has(ev.action) || TERMINAL_BAD.has(ev.action)) settle(TERMINAL_BAD.has(ev.action) ? 'failed' : 'done');
  return a;
}
function settle(to, origin) {
  // Pipeline cursors leave soon after their run ends.
  for (const c of cursors.values()) {
    if (c.node.dataset.origin === 'stage' && c.node.classList.contains('on')) { clearTimeout(c.hide); c.hide = setTimeout(() => c.node.classList.remove('on'), 1500); }
  }
  for (const a of agents.values()) {
    if (a.state === 'working' && (!origin || a.origin === origin)) { a.state = to; a.running.clear(); }
  }
}

let rosterFrame = 0;
function drawRoster() {
  if (rosterFrame) return;
  rosterFrame = requestAnimationFrame(() => {
    rosterFrame = 0;
    const seen = [...agents.values()].sort((a, b) => (b.state === 'working') - (a.state === 'working'));
    const open = new Set([...$('agentList').querySelectorAll('details[open]')].map((d) => d.dataset.name));
    $('agentList').replaceChildren(...seen.map((a) => {
      const card = el(`li.agent.${a.state}`, { dataset: { name: a.name } },
        el('div.agent-head', {}, el('i.dot'), el('b', { text: titleOf(a.name) }), badge(a.origin), el('span.st', { text: a.state })),
        el('p.doing', { text: a.action }),
        el('details', { dataset: { name: a.name }, open: open.has(a.name) }, el('summary', { text: `History (${a.history.length})` }),
          el('ul', {}, a.history.map((h) => el('li', { text: h.text })))));
      card.style.setProperty('--agent', a.color);
      return card;
    }));
    if (!seen.length) $('agentList').append(el('li.empty', {}, el('b', { text: 'No activity in this project yet' }), el('p', { text: 'Make a video, edit the timeline, or drive the project from Claude Code. Only recorded events show up here.' })));
    const idle = Object.keys(COLORS).filter((n) => n !== 'operator' && !agents.has(n));
    $('idleSummary').textContent = `Idle roster (${idle.length})`;
    $('idleList').replaceChildren(...idle.map((n) => {
      const li = el('li', {}, el('i.dot'), el('span', { text: titleOf(n) }), el('small', { text: 'idle' }));
      li.style.setProperty('--agent', COLORS[n]);
      return li;
    }));
    $('presence').replaceChildren(...seen.filter((a) => a.state === 'working').slice(0, 6).map((a) => {
      const chip = el('span.who', { title: `${titleOf(a.name)} (${badgeText(a.origin)}): ${a.action}`, text: a.name.slice(0, 2) });
      chip.style.setProperty('--agent', a.color);
      chip.classList.add(`o-${a.origin}`);
      return chip;
    }));
  });
}

function logRow(ev) {
  const li = el('li', { dataset: { origin: ev.origin } },
    el('time', { text: new Date((ev.time || 0) * 1000).toLocaleTimeString([], { hour12: false }) }),
    badge(ev.origin),
    el('b', { text: shortName(ev.agent) }),
    el('span', { text: describe(ev) }));
  li.style.setProperty('--agent', colorFor(shortName(ev.agent)));
  return li;
}
function appendLog(ev) {
  if (ev.action === 'render.progress') return;
  $('logList').prepend(logRow(ev));
  while ($('logList').childElementCount > 500) $('logList').lastElementChild.remove();
  $('logEmpty').hidden = true;
}

function stageProgress(ev) {
  if (ev.origin !== 'stage' && !(ev.origin === 'system')) return;
  const box = $('stageProgress');
  if (TERMINAL_OK.has(ev.action) || TERMINAL_BAD.has(ev.action)) { box.hidden = true; return; }
  if (ev.origin !== 'stage' || typeof ev.progress !== 'number') return;
  box.hidden = false;
  $('stageText').textContent = `${shortName(ev.agent)} · ${describe(ev)}`;
  $('stagePct').textContent = `${Math.round(ev.progress)}%`;
  $('stageBar').value = ev.progress;
}

/* ---------------------------------------------------------------- cursors */

const layer = () => $('cursorLayer');
function cursorFor(ev) {
  const key = ev.agent_id || ev.agent;
  let c = cursors.get(key);
  if (!c) {
    const name = shortName(ev.agent === 'main' ? 'director' : ev.agent);
    const node = el('div.cursor', { dataset: { agent: name, origin: ev.origin } });
    node.innerHTML = '<svg width="20" height="22" viewBox="0 0 20 22" aria-hidden="true"><path d="M2 1.500 18 10l-7.200 1.800L7.500 20z"/></svg>';
    node.append(el('span.tagline', {}, el('b', { text: name }), badge(ev.origin)));
    node.style.setProperty('--agent', colorFor(name));
    node.style.setProperty('--lift', `${(cursors.size % 2) * 22}px`);
    layer().append(node);
    c = { node, x: innerWidth - 60, y: 90, vx: 0, vy: 0, target: null, frame: 0, hide: 0 };
    cursors.set(key, c);
  }
  return c;
}

function pointOf(target) {
  const value = typeof target === 'function' ? target() : target;
  if (!value) return null;
  if (value instanceof Element) {
    const r = value.getBoundingClientRect();
    if (!r.width && !r.height) return null;
    return { x: r.left + Math.min(r.width * 0.5, 60), y: r.top + r.height * 0.55 };
  }
  return value;
}

/** Critically damped spring toward a (possibly moving) target. */
function moveCursor(c, target) {
  c.target = target;
  c.node.classList.add('on');
  clearTimeout(c.hide);
  c.hide = setTimeout(() => c.node.classList.remove('on'), 9000);
  if (c.frame) return;
  let prev = performance.now();
  const step = (now) => {
    const goal = pointOf(c.target) || { x: c.x, y: c.y };
    const dt = Math.min(0.032, Math.max(0.001, (now - prev) / 1000));
    prev = now;
    if (reducedMotion()) { c.x = goal.x; c.y = goal.y; c.vx = 0; c.vy = 0; }
    else {
      const k = 190;
      const damping = 2 * Math.sqrt(k) * 0.92;
      c.vx += (k * (goal.x - c.x) - damping * c.vx) * dt;
      c.vy += (k * (goal.y - c.y) - damping * c.vy) * dt;
      c.x += c.vx * dt;
      c.y += c.vy * dt;
    }
    const x = Math.max(2, Math.min(innerWidth - 24, c.x));
    const y = Math.max(2, Math.min(innerHeight - 30, c.y));
    c.node.style.transform = `translate3d(${x}px, ${y}px, 0)`;
    c.node.classList.toggle('flip', x > innerWidth - 170);
    const settled = Math.hypot(goal.x - c.x, goal.y - c.y) < 0.6 && Math.hypot(c.vx, c.vy) < 6;
    c.frame = settled && now - c.since > 1200 ? 0 : requestAnimationFrame(step);
  };
  c.since = prev;
  c.frame = requestAnimationFrame(step);
}
function pulse(ev) {
  const c = cursors.get(ev.agent_id || ev.agent);
  if (c) {
    c.node.classList.remove('pulse');
    void c.node.offsetWidth;
    c.node.classList.add('pulse', 'on');
  }
  requestAnimationFrame(() => requestAnimationFrame(() => {
    $('agentList').querySelector(`.agent[data-name="${shortName(ev.agent)}"] .dot`)?.animate([{ transform: 'scale(1)' }, { transform: 'scale(2.2)' }, { transform: 'scale(1)' }], { duration: 500 });
  }));
}
function clearCursors() {
  for (const c of cursors.values()) { cancelAnimationFrame(c.frame); clearTimeout(c.hide); c.node.remove(); }
  cursors.clear();
}

const visible = (node) => node && node.getBoundingClientRect().width > 0;
function laneTime(track, t) {
  const lane = laneFor(track);
  const scroller = $('tlScroll');
  if (!visible(lane)) return document.querySelector('[data-mtab="timeline"]');
  const total = lane.getBoundingClientRect();
  const view = scroller.getBoundingClientRect();
  return { x: Math.max(view.left + 8, Math.min(view.right - 8, total.left + xOf(t))), y: total.top + total.height / 2 };
}

function reveal(node) {
  if (!node) return;
  const view = $('tlScroll');
  const r = node.getBoundingClientRect();
  const v = view.getBoundingClientRect();
  if (r.width && (r.right < v.left + 20 || r.left > v.right - 20)) view.scrollLeft += r.left - v.left - 40;
}

/** Where on screen this operation happens (old or new DOM). */
function targetFor(op) {
  const nav = () => document.querySelector('[data-mtab="timeline"]');
  const byId = op.id;
  if (op.op === 'undo' || op.op === 'redo') return $(`${op.op}Btn`);
  if (op.op === 'set_project') return $('stage');
  if (op.op === 'set_meta') return document.querySelector('[data-side="inspector"]');
  if (op.op === 'set_captions') return () => laneTime('captions', 0);
  const found = byId ? find(state.tl, byId) : null;
  const node = () => itemNode(byId);
  if (!found) {
    const track = { add_clip: 'video', add_text: 'text', add_overlay: 'overlay', add_audio: 'audio' }[op.op];
    if (!track) return nav;
    let t = op.start || 0;
    if (track === 'video' && state.tl) t = videoLayout(state.tl)[(op.index ?? state.tl.tracks.video.length) - 1]?.[1] || 0;
    return () => itemNode(op.id) || laneTime(track, t);
  }
  reveal(node());
  const edgePoint = (edge) => () => {
    const n = node();
    if (!visible(n)) return nav();
    const r = n.getBoundingClientRect();
    return { x: edge === 'left' ? r.left + 3 : r.right - 3, y: r.top + r.height / 2 };
  };
  if (op.op === 'trim_clip') return edgePoint(Math.abs(found.item.in - op.in) > 0.001 ? 'left' : 'right');
  if (op.op === 'set_transition') return () => (visible(junctionNode(op.id)) ? junctionNode(op.id) : visible(node()) ? node() : nav());
  return () => (visible(node()) ? node() : nav());
}

/* ---------------------------------------------------------------- animation queue */

const wait = (ms) => new Promise((resolve) => setTimeout(resolve, ms));
const pace = () => (queue.length > 20 ? 70 : reducedMotion() ? 60 : 360);

async function playOp(ev, token, source) {
  const op = ev.op || { op: 'create' };
  const ms = pace() / (source?.speed ? Math.sqrt(source.speed) : 1);
  const job = state.job;
  const current = state.tl;
  const stale = !source && current && ev.version <= current.version;
  const actor = ev.origin !== 'user';
  let cursor = null;
  if (actor) {
    cursor = cursorFor(ev);
    moveCursor(cursor, targetFor(op));
    await wait(ms * 0.9);
    if (token !== generation) return;
  }
  if (!stale) {
    let next = null;
    if (source) next = source.apply(ev);
    else if (current) next = applyOp(current, op);
    if (next) next.version = ev.version;
    else if (!source) {
      const latest = await api(`/api/timeline/${job}`).catch(() => null);
      // The captions payload carries only a count: take the captions alone so later ops still animate.
      next = latest && op.op === 'set_captions' && current
        ? { ...current, version: ev.version, caption_style: latest.caption_style, tracks: { ...current.tracks, captions: latest.tracks.captions } }
        : latest;
    }
    if (token !== generation || job !== state.job) return;
    if (next) {
      document.documentElement.style.setProperty('--actor', colorFor(shortName(ev.agent)));
      setTimeline(next, { event: ev, ms });
    }
  }
  const after = () => itemNode(op.op === 'split_clip' ? op.new_id : op.id);
  if (cursor && op.id && after() && op.op !== 'trim_clip' && op.op !== 'set_transition') moveCursor(cursor, () => after() || targetFor(op));
  if (op.op === 'add_text' || op.op === 'edit_text') {
    const t = find(state.tl, op.id);
    if (t?.track === 'text' && actor) emit('seekshow', t.item.start + Math.min(0.2, t.item.duration / 2));
    typeOverlay(op.id, ms);
  }
  if (op.op === 'set_reframe') {
    const i = state.tl?.tracks.video.findIndex((x) => x.id === op.id);
    if (i >= 0) emit('seekshow', videoLayout(state.tl)[i][0] + 0.05);
    showReticle(op.x, op.y, colorFor(shortName(ev.agent)), ms);
  }
  if (actor) await wait(ms);
}

async function drain() {
  if (busy) return;
  busy = true;
  while (queue.length) {
    const item = queue.shift();
    try { await playOp(item, generation); } catch (error) { fail(error); }
  }
  busy = false;
  reconcile(generation).catch(() => {});
}

/** Once the queue is idle, replace the event-built state with the server's copy of the same version. */
async function reconcile(token) {
  const job = state.job;
  const latest = await api(`/api/timeline/${job}`);
  if (token !== generation || job !== state.job || busy || queue.length) return;
  if (latest.version === state.tl?.version && JSON.stringify(latest.tracks) !== JSON.stringify(state.tl.tracks)) setTimeline(latest);
}

/** Feed one recorded event. history=true: already happened before the page opened it. */
export function ingest(ev, { history = false } = {}) {
  events.push(ev);
  appendLog(ev);
  emit('record', ev);
  const agent = updateRoster(ev, !history);
  stageProgress(ev);
  $('replayBtn').disabled = !events.some((e) => e.action === 'timeline.op');
  drawRoster();
  if (history && ev.action === 'segment.rendered' && ev.waveform && ev.target) state.renderedWaves.set(ev.target, ev.waveform);
  if (history && ev.action === 'timeline.op' && ev.target) state.renderedWaves.delete(ev.target);
  if (history || replay) return;
  if (ev.action === 'timeline.created') {
    api(`/api/timeline/${state.job}`).then((tl) => { if (!state.tl || state.tl.version < tl.version) setTimeline(tl); }).catch(() => {});
  } else if (ev.action === 'timeline.op') {
    if (ev.origin === 'user' && state.tl && ev.version <= state.tl.version) return;
    queue.push(ev);
    drain();
  } else if (agent && ev.origin === 'claude') {
    if (ev.action === 'agent.started') {
      moveCursor(cursorFor(ev), () => $('agentList').querySelector(`.agent[data-name="${agent.name}"] .dot`) || document.querySelector('[data-side="agents"]'));
    }
    pulse(ev);
  }
  if (ev.action === 'segment.rendered' && ev.waveform && ev.target) state.renderedWaves.set(ev.target, ev.waveform);
  if (ev.action === 'timeline.op' && ev.target) state.renderedWaves.delete(ev.target);
  emit('jobevent', ev);
}

/** After loading history, anything still "working" from a job that is not running is finished. */
export function closeHistory(running) {
  if (!running) { settle('done'); $('stageProgress').hidden = true; }
  drawRoster();
}

export function reset() {
  generation += 1;
  queue.length = 0;
  busy = false;
  replay = null;
  events = [];
  agents.clear();
  clearCursors();
  $('logList').replaceChildren();
  emit('recordclear');
  $('logEmpty').hidden = false;
  $('stageProgress').hidden = true;
  $('replayBtn').disabled = true;
  $('replayFlag').hidden = true;
  state.replaying = false;
  drawRoster();
}

/* ---------------------------------------------------------------- replay */

export async function startReplay(speed) {
  if (replay || !state.tl || !events.length) return;
  setPlaying(false);
  const recorded = events.slice();
  const final = structuredClone(state.tl);
  generation += 1;
  queue.length = 0;
  busy = false;
  const token = generation;
  const stack = [];
  const redo = [];
  let shadow = { ...structuredClone(final), version: 0, tracks: emptyTracks() };
  replay = { final, recorded };
  state.replaying = true;
  $('replayFlag').hidden = false;
  agents.clear();
  clearCursors();
  $('logList').replaceChildren();
  emit('recordclear');
  select(null);
  setTimeline(shadow);
  emit('replay', true);
  const apply = (ev) => {
    const op = ev.op || {};
    let next;
    if (op.op === 'undo') { next = stack.pop(); if (next) redo.push(shadow); }
    else if (op.op === 'redo') { next = redo.pop(); if (next) stack.push(shadow); }
    else {
      next = op.op === 'set_captions'
        ? { ...structuredClone(shadow), tracks: { ...structuredClone(shadow.tracks), captions: structuredClone(final.tracks.captions) } }
        : applyOp(shadow, op);
      if (next) { stack.push(shadow); redo.length = 0; }
    }
    if (next) shadow = structuredClone(next);
    return next ? structuredClone(next) : null;
  };
  let previous = recorded[0]?.time || 0;
  for (const ev of recorded) {
    if (token !== generation) return;
    const gap = Math.min(1.2, Math.max(0, ev.time - previous));
    previous = ev.time;
    await wait((gap * 1000) / speed);
    if (token !== generation) return;
    appendLog(ev);
    emit('record', ev);
    updateRoster(ev, false);
    stageProgress(ev);
    drawRoster();
    if (ev.action === 'timeline.op') await playOp(ev, token, { apply, speed });
  }
  if (token === generation) endReplay();
}

export function endReplay() {
  if (!replay) return;
  const { final, recorded } = replay;
  generation += 1;
  replay = null;
  state.replaying = false;
  $('replayFlag').hidden = true;
  agents.clear();
  clearCursors();
  $('logList').replaceChildren();
  emit('recordclear');
  events = [];
  for (const ev of recorded) ingest(ev, { history: true });
  closeHistory(state.detail?.running);
  setTimeline(final);
  emit('replay', false);
}

export function init() {
  setInterval(() => {
    let changed = false;
    for (const a of agents.values()) {
      if (a.state === 'working' && a.origin === 'stage' && a.at && performance.now() - a.at > 8000) { a.state = 'done'; changed = true; }
    }
    if (changed) drawRoster();
  }, 1500);
  $('replayBtn').addEventListener('click', () => startReplay(Number($('replaySpeed').value)).catch(fail));
  $('replayStopBtn').addEventListener('click', endReplay);
  drawRoster();
}
