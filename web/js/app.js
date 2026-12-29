/* Bootstrap: project loading, top bar, tabs and keyboard shortcuts. */
import { $, el, api, post, toast, fail, icon } from './util.js';
import { state, on, emit, setTimeline, select, seek, sendOp, refreshMedia, lockReason } from './store.js';
import { duration } from './model.js';
import * as timeline from './timeline.js';
import * as preview from './preview.js';
import * as inspector from './inspector.js';
import * as agents from './agents.js';
import * as library from './library.js';
import * as stream from './stream.js';
import * as studio from './studio.js';
import * as motion from './motion.js';

let opening = 0;
let detailTimer = 0;
const encoderName = (enc) => (enc ? ['nvenc', 'qsv', 'vaapi'].find((k) => enc[k]) : null);

/* ---------------------------------------------------------------- chrome */

function chips() {
  const c = state.caps;
  const chip = (label, ok, title) => el(`span.engine${ok ? '.ok' : '.off'}`, { title }, el('i'), label);
  const gpu = encoderName(c.encoders);
  $('engineChips').replaceChildren(
    chip(c.render ? (gpu ? `GPU ${gpu.toUpperCase()}` : 'CPU render') : 'Render unavailable', c.render, c.render ? 'Encoder detected with a real test encode' : 'Render module not available'),
    chip(c.whisper ? 'Whisper' : 'No Whisper', c.whisper, c.whisper ? 'Local transcription available' : 'faster-whisper is not installed'),
    chip(c.claude ? 'Claude ready' : c.claude_status === 'signed-out' ? 'Claude: sign in' : 'Claude off', c.claude, c.claude ? 'Claude Code is signed in. Nothing is sent without consent.' : c.claude_status === 'signed-out' ? 'Claude Code is installed but not signed in' : 'Claude Code CLI not found'),
  );
}

function actions() {
  const d = state.detail;
  const running = !!d?.running;
  const queued = d?.queued || 0;
  const hasClips = !!state.tl?.tracks.video.length;
  const locked = !!lockReason();
  $('undoBtn').disabled = !state.tl || locked;
  $('redoBtn').disabled = !state.tl || locked;
  $('renderBtn').disabled = !hasClips || running || !!queued || !state.caps?.render || state.replaying;
  $('exportBtn').disabled = $('renderBtn').disabled;
  $('stopBtn').hidden = !running && !queued;
  $('resumeBtn').hidden = !(d?.resumable && !running);
  const pill = $('jobState');
  const status = running ? `${d.mode === 'render' ? 'rendering' : d.mode === 'claude' ? 'claude running' : 'assembling'}` : queued ? `queued #${queued}` : d?.state?.status;
  pill.hidden = !status || status === 'created';
  pill.textContent = status || '';
  pill.dataset.status = running ? 'running' : status || '';
}

function outputs() {
  const d = state.detail;
  const bar = $('outputsBar');
  const files = d?.outputs || [];
  const video = [`${state.job}.mp4`, `${state.job}.preview.mp4`].find((n) => files.includes(n));
  const segments = d?.running ? d.segments || [] : [];
  $('renderModeBtn').disabled = !video && !segments.length;
  bar.hidden = !files.length && !segments.length;
  bar.replaceChildren();
  const show = (src, label) => () => preview.setMode('rendered', { src, label });
  if (segments.length) {
    bar.append(el('b', { text: 'Segments' }), ...segments.map((name, i) => el('button.btn.small.ghost', { type: 'button', text: `${i + 1}`, title: name, onclick: show(`/api/segment/${state.job}/${encodeURIComponent(name)}`, `segment ${i + 1}`) })));
  }
  if (files.length) {
    if (video) bar.append(el('button.btn.small', { type: 'button', text: video.includes('.preview.') ? 'Play preview render' : 'Play export', onclick: show(`/output/${video}?v=${Math.round(d.updated)}`, video.includes('.preview.') ? 'preview render' : 'full export') }));
    bar.append(...files.map((name) => el('a.dl', { href: `/output/${name}?download=1`, download: name, text: name.slice(13) })));
  }
  // The rendered view must not outlive the file it was showing.
  if (!video && !segments.length) preview.setMode('live');
}

async function refreshDetail() {
  const job = state.job;
  if (!job) return;
  const detail = await api(`/api/jobs/${job}`);
  if (job !== state.job) return;
  const was = state.detail?.running;
  const waited = state.detail?.queued;
  state.detail = detail;
  actions();
  outputs();
  if (was !== detail.running || waited !== detail.queued) { emit('detail'); timeline.render(); refreshJobs(); }
  if (was && !detail.running) {
    agents.closeHistory(false);
    if (detail.has_timeline && (!state.tl || state.tl.version !== detail.version)) setTimeline(await api(`/api/timeline/${job}`));
  }
  clearTimeout(detailTimer);
  if (detail.running || detail.queued) detailTimer = setTimeout(() => refreshDetail().catch(() => {}), 1500);
}

/** Every waiting or running job, whichever project is open. */
let queueTimer = 0;
function drawQueue(jobs, active, queue) {
  const rows = [active, ...queue].filter(Boolean);
  $('queueBox').hidden = !queue.length;
  $('queueList').replaceChildren(...rows.map((id, i) => {
    const title = jobs.find((j) => j.job === id)?.title || id;
    return el('li', { dataset: { now: String(id === active) } },
      el('button', { type: 'button', text: title, title: 'Open this project', onclick: () => openJob(id).catch(fail) }),
      el('span', { text: id === active ? 'working' : `next #${active ? i : i + 1}` }),
      el('button.btn.small.ghost', { type: 'button', text: 'Cancel', 'aria-label': `Cancel ${title}`, onclick: () => post('/api/cancel', { job: id }).then(refreshJobs).then(refreshDetail).catch(fail) }));
  }));
  clearTimeout(queueTimer);
  if (queue.length) queueTimer = setTimeout(() => refreshJobs().catch(() => {}), 2000);
}

async function refreshJobs() {
  const { jobs, active, queue } = await api('/api/jobs');
  drawQueue(jobs, active, queue);
  $('jobSelect').replaceChildren(el('option', { value: '', text: 'No project open' }), ...jobs.map((j) => el('option', {
    value: j.job, selected: j.job === state.job,
    text: `${j.title} · ${j.format || ''} · ${j.job.slice(0, 6)}${j.running ? ' · running' : ''}`,
  })));
}

export async function openJob(job) {
  const token = ++opening;
  stream.disconnect();
  clearTimeout(detailTimer);
  agents.reset();
  preview.setMode('live');
  state.job = job;
  state.detail = null;
  state.selection = null;
  state.playhead = 0;
  state.renderedWaves.clear();
  setTimeline(null);
  history.replaceState(null, '', `${location.pathname}${location.search}${job ? `#${job}` : ''}`);
  if (!job) { actions(); outputs(); refreshJobs(); return; }
  const [detail, events] = await Promise.all([api(`/api/jobs/${job}`), api(`/api/events/${job}?offset=0`)]);
  if (token !== opening) return;
  state.detail = detail;
  for (const ev of events.events) agents.ingest(ev, { history: true });
  agents.closeHistory(detail.running);
  if (detail.has_timeline) setTimeline(await api(`/api/timeline/${job}`));
  if (token !== opening) return;
  stream.connect(job, events.offset, (ev) => agents.ingest(ev));
  actions();
  outputs();
  emit('opened');
  await refreshJobs();
  if (detail.running || detail.queued) refreshDetail();
}

async function render(quality) {
  try {
    const { queued } = await post(`/api/render/${state.job}`, { quality, encoder: 'auto' });
    toast(`${quality === 'full' ? 'Export' : 'Preview render'} ${queued ? `queued, position ${queued}` : 'started'}`);
    stream.wake();
    showSide('agents');
    await refreshDetail();
  } catch (error) { fail(error); }
}

/* ---------------------------------------------------------------- tabs, drawer, mobile */

const narrow = () => matchMedia('(max-width: 767px)').matches;
function showSide(name) {
  if (studio.isActive() && name !== 'agents') return; // the roster stays put while recording
  for (const tab of $('sidePanel').querySelectorAll('[data-side]')) tab.setAttribute('aria-selected', String(tab.dataset.side === name));
  for (const body of $('sidePanel').querySelectorAll('[data-sidebody]')) body.hidden = body.dataset.sidebody !== name;
}
function showMobile(name) {
  document.body.dataset.tab = name;
  for (const b of document.querySelectorAll('[data-mtab]')) b.setAttribute('aria-current', String(b.dataset.mtab === name));
  if (name === 'agents' || name === 'inspector') showSide(name);
  if (name === 'timeline') requestAnimationFrame(() => timeline.autoFit());
}
function drawer(open) {
  document.body.classList.toggle('drawer-open', open);
  $('drawerBtn').setAttribute('aria-expanded', String(open));
}

function keyboard(event) {
  const target = event.target;
  const typing = target.closest('input:not([type="range"]):not([type="checkbox"]):not([type="radio"]), textarea, select');
  const mod = event.ctrlKey || event.metaKey;
  const key = event.key.toLowerCase();
  if (key === 'escape' && studio.isActive()) { studio.set(false); return; }
  if (mod && key === 'z' && !typing) { event.preventDefault(); if (state.tl) sendOp({ op: event.shiftKey ? 'redo' : 'undo' }); return; }
  if (mod && key === 'y' && !typing) { event.preventDefault(); if (state.tl) sendOp({ op: 'redo' }); return; }
  if (typing || mod || event.altKey) return;
  if (key === 'escape') { drawer(false); select(null); return; }
  if (target.closest('button, a, summary') && (key === ' ' || key === 'enter')) return;
  if (key === ' ' || key === 'k') { event.preventDefault(); preview.setPlaying(key === 'k' ? false : !state.playing); }
  else if (key === 'l') preview.setPlaying(true);
  else if (key === 'j') preview.step(-30);
  else if (key === 'arrowleft') { event.preventDefault(); preview.step(event.shiftKey ? -10 : -1); }
  else if (key === 'arrowright') { event.preventDefault(); preview.step(event.shiftKey ? 10 : 1); }
  else if (key === 'home') { event.preventDefault(); seek(0, { user: true, follow: true }); }
  else if (key === 'end') { event.preventDefault(); seek(duration(state.tl), { user: true, follow: true }); }
  else if (key === 's') timeline.splitAtPlayhead();
  else if (key === 'delete' || key === 'backspace') { event.preventDefault(); timeline.deleteSelection(); }
}

/* ---------------------------------------------------------------- boot */

async function boot() {
  [state.caps, state.styles] = await Promise.all([api('/api/capabilities'), api('/api/styles')]);
  $('undoBtn').append(icon('undo'));
  $('redoBtn').append(icon('redo'));
  $('drawerBtn').append(icon('panel'));
  chips();
  timeline.init();
  preview.init();
  inspector.init();
  agents.init();
  library.init(openJob);
  studio.init({ showSide });
  motion.init(async (job) => { await openJob(job); studio.set(true); });
  await refreshMedia();

  $('jobSelect').addEventListener('change', (e) => openJob(e.target.value).catch(fail));
  $('undoBtn').addEventListener('click', () => sendOp({ op: 'undo' }));
  $('redoBtn').addEventListener('click', () => sendOp({ op: 'redo' }));
  $('renderBtn').addEventListener('click', () => render('preview'));
  $('exportBtn').addEventListener('click', () => render('full'));
  $('stopBtn').addEventListener('click', () => post('/api/cancel', { job: state.job }).then(() => toast('Stopping…')).catch(fail));
  $('resumeBtn').addEventListener('click', () => post(`/api/resume/${state.job}`, {}).then(() => { stream.wake(); return refreshDetail(); }).catch(fail));
  for (const tab of $('sidePanel').querySelectorAll('[data-side]')) tab.addEventListener('click', () => showSide(tab.dataset.side));
  for (const b of document.querySelectorAll('[data-mtab]')) b.addEventListener('click', () => showMobile(b.dataset.mtab));
  $('drawerBtn').addEventListener('click', () => drawer(!document.body.classList.contains('drawer-open')));
  addEventListener('keydown', keyboard);

  on('timeline', actions);
  // Runs can create their own input files (motion scenes): reload the bin once per unknown name.
  const looked = new Set();
  on('timeline', ({ tl }) => {
    const unknown = Object.values(tl?.tracks || {}).flat().map((it) => it.file).filter((f) => f && !state.mediaByName.has(f) && !looked.has(f));
    if (!unknown.length) return;
    for (const f of unknown) looked.add(f);
    refreshMedia().catch(fail);
  });
  on('replay', () => { actions(); timeline.render(); inspector.render(); });
  on('playing', () => {});
  on('userop', () => stream.wake());
  on('seekshow', (t) => { if (!state.playing) seek(t, { follow: true }); });
  on('showagents', () => { showSide('agents'); if (narrow()) showMobile('agents'); });
  on('inspect', () => { showSide('inspector'); if (narrow()) showMobile('inspector'); else drawer(true); });
  on('selection', (meta) => { if (meta?.user && state.selection && !narrow()) showSide('inspector'); });
  let jobTimer = 0;
  on('jobevent', (ev) => {
    if (ev.action.startsWith('job.') || ['complete', 'failed', 'cancelled', 'segment.rendered', 'render.started', 'session.started'].includes(ev.action)) {
      clearTimeout(jobTimer);
      jobTimer = setTimeout(() => refreshDetail().catch(() => {}), 250);
    }
  });

  await refreshJobs();
  const wanted = location.hash.slice(1);
  const { jobs, active } = await api('/api/jobs');
  const initial = jobs.find((j) => j.job === wanted)?.job || active;
  if (initial) await openJob(initial);
  else if (narrow()) showMobile('media');
  actions();
  document.body.dataset.ready = 'true';
}

boot().catch(fail);
