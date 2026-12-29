/* Left column: media bin, assemble brief, brand kits, templates and trend evidence. */
import { $, el, api, post, toast, fail, seconds } from './util.js';
import { state, on, emit, refreshMedia, sendOp, setTimeline } from './store.js';
import { thumbUrl } from './assets.js';
import { setBrands } from './inspector.js';

let openJob = async () => {};
let brands = [];
const analyses = new Map();
const enc = encodeURIComponent;

/* ---------------------------------------------------------------- media */

async function upload(files) {
  const bar = $('uploadProgress');
  for (const file of files) {
    bar.hidden = false;
    bar.value = 0;
    try {
      await new Promise((resolve, reject) => {
        const xhr = new XMLHttpRequest();
        xhr.open('POST', `/api/upload?name=${enc(file.name)}`);
        xhr.upload.onprogress = (e) => { if (e.lengthComputable) bar.value = e.loaded / e.total; };
        xhr.onload = () => {
          let body = {};
          try { body = JSON.parse(xhr.responseText); } catch { /* keep default */ }
          if (xhr.status < 300) resolve(body); else reject(new Error(`${file.name}: ${body.error || 'upload failed'}`));
        };
        xhr.onerror = () => reject(new Error(`${file.name}: upload failed`));
        xhr.send(file);
      });
      state.picked.add(file.name);
      await refreshMedia();
    } catch (error) { fail(error); }
  }
  bar.hidden = true;
}

async function analyze(name) {
  analyses.set(name, { pending: true });
  drawMedia();
  try {
    let data = await api(`/api/media/${enc(name)}/analysis`);
    while (data.pending) {
      await new Promise((r) => setTimeout(r, 1500));
      data = await api(`/api/media/${enc(name)}/analysis`);
    }
    analyses.set(name, data);
    await refreshMedia();
  } catch (error) { analyses.delete(name); fail(error); drawMedia(); }
}

function addToTimeline(m) {
  const tl = state.tl;
  if (!tl) return;
  if (m.kind === 'video') sendOp({ op: 'add_clip', file: m.name, in: 0, out: Math.floor(m.duration * 1000) / 1000 });
  else if (m.kind === 'audio') sendOp({ op: 'add_audio', file: m.name, in: 0, out: Math.floor(m.duration * 1000) / 1000, start: 0 });
  else sendOp({ op: 'add_overlay', file: m.name, out: 3, start: Math.round(state.playhead * 1000) / 1000, layout: 'pip-tr' });
}

function mediaCard(m) {
  const thumb = el(`div.thumb.${m.kind}`);
  if (m.kind !== 'audio') {
    thumb.style.backgroundImage = `url("${thumbUrl(m.name, m.kind === 'image' ? 1 : 8)}")`;
    if (m.kind === 'video') {
      thumb.style.backgroundSize = '800% 100%';
      thumb.style.backgroundPosition = `${(3 / 7) * 100}% 50%`;
      thumb.addEventListener('pointermove', (e) => {
        const r = thumb.getBoundingClientRect();
        const i = Math.max(0, Math.min(7, Math.floor(((e.clientX - r.left) / r.width) * 8)));
        thumb.style.backgroundPosition = `${(i / 7) * 100}% 50%`;
      });
    }
  }
  if (m.duration) thumb.append(el('span.dur', { text: seconds(m.duration) }));
  const data = analyses.get(m.name);
  const chips = el('div.meta', {},
    el('span.chip', { text: m.kind }),
    m.width ? el('span.chip', { text: `${m.width}×${m.height}` }) : null,
    m.kind === 'video' ? el('span.chip', { text: m.audio ? 'audio' : 'no audio' }) : null,
    m.analyzed ? el('span.chip.good', { text: 'analyzed' }) : null);
  let report = null;
  if (data && !data.pending) {
    const lufs = data.loudness?.I;
    report = el('p.hint', { text: `${data.scenes?.length ?? 0} scene cuts · ${data.silences?.length ?? 0} silent spans${lufs !== null && lufs !== undefined ? ` · ${lufs} LUFS` : ''}` });
  }
  return el('li.media', { dataset: { name: m.name } },
    el('label.pick', {}, el('input', { type: 'checkbox', checked: state.picked.has(m.name), 'aria-label': `Select ${m.name}`,
      onchange: (e) => { if (e.target.checked) state.picked.add(m.name); else state.picked.delete(m.name); selectionChanged(); } }), thumb),
    el('div.info', {}, el('b', { text: m.name, title: m.name }), chips, report,
      el('div.media-actions', {},
        el('button.btn.small.ghost.addbtn', { type: 'button', text: 'Add to timeline', disabled: !state.tl, onclick: () => addToTimeline(m) }),
        m.kind === 'video' ? el('button.btn.small.ghost', { type: 'button', disabled: !!data?.pending, text: data?.pending ? 'Analyzing…' : 'Analyze', onclick: () => analyze(m.name) }) : null)));
}

function drawMedia() {
  $('mediaList').replaceChildren(...state.media.map(mediaCard));
  if (!state.media.length) $('mediaList').append(el('li.empty', {}, el('b', { text: 'The bin is empty' }), el('p', { text: 'Drop clips above, or copy files into the input folder and reload.' })));
  selectionChanged();
}
function selectionChanged() {
  const n = state.picked.size;
  $('binCount').textContent = `${state.media.length} file${state.media.length === 1 ? '' : 's'}${n ? ` · ${n} selected` : ''}`;
  $('newProjectBtn').disabled = !n;
  $('makeBtn').disabled = !n;
  $('assembleSelection').textContent = n ? `Using ${n} selected file${n === 1 ? '' : 's'}: ${[...state.picked].join(', ')}` : 'Select footage in the Media tab first.';
  assembleState();
  emit('picked');
}

/* ---------------------------------------------------------------- assemble */

const mode = () => $('assembleForm').querySelector('input[name="mode"]:checked').value;
let format = '9:16';
const PLACES = { '9:16': 'Reels, TikTok, Shorts', '16:9': 'YouTube', '1:1': 'Square', '4:5': 'Feed' };

function assembleState() {
  const claude = mode() === 'claude';
  $('consentBox').hidden = !claude;
  $('assembleBtn').disabled = !state.picked.size || !state.caps?.render || (claude && !$('consentCheck').checked);
  $('assembleBtn').textContent = claude ? 'Make my video with Claude agents' : 'Make my video';
  if (state.caps && !state.caps.render) $('assembleError').textContent = 'Rendering is not available yet in this install.';
}

function setupAssemble() {
  const caps = state.caps;
  const claudeRadio = $('assembleForm').querySelector('input[value="claude"]');
  claudeRadio.disabled = !caps.claude;
  $('claudeReason').textContent = caps.claude ? 'Real Claude Code agents plan and edit. Needs your consent.' : caps.claude_status === 'signed-out' ? 'Claude Code is installed but not signed in. Run "claude" in a terminal, sign in, then reload.' : 'Unavailable: Claude Code CLI not found on this computer.';
  $('transcribeCheck').disabled = !caps.whisper;
  // Subtitles and sentence-safe cuts need a transcript, so default to on whenever it is possible.
  $('transcribeCheck').checked = !!caps.whisper;
  $('transcribeReason').textContent = caps.whisper ? 'Uses faster-whisper on this computer.'
    : caps.whisper_checked ? 'Unavailable: faster-whisper is not installed (see requirements-optional.txt).' : 'Unavailable: the analysis module is not ready.';
  for (const s of state.styles) $('styleSelect').append(el('option', { value: s.id, text: `${s.name} · ${s.family}` }));
  $('formatSeg').replaceChildren(...Object.keys(caps.formats).map((f) => el('button', { type: 'button', role: 'radio', 'aria-checked': String(f === format), title: f, onclick: (e) => {
    format = f;
    for (const b of $('formatSeg').children) b.setAttribute('aria-checked', String(b === e.currentTarget));
  } }, PLACES[f] || f, el('small', { text: f }))));
  $('styleSelect').addEventListener('change', () => { $('styleNote').textContent = state.styles.find((s) => s.id === $('styleSelect').value)?.direction || ''; });
  $('assembleForm').addEventListener('change', assembleState);
  $('assembleForm').addEventListener('submit', async (event) => {
    event.preventDefault();
    $('assembleError').textContent = '';
    $('assembleBtn').disabled = true;
    try {
      const result = await post('/api/assemble', {
        mode: mode(), files: [...state.picked], brief: $('briefInput').value, style: $('styleSelect').value, format,
        duration: Number($('durationInput').value), language: $('languageSelect').value, transcribe: $('transcribeCheck').checked,
        consent: $('consentCheck').checked, pace: $('paceSelect').value || null, quality: $('qualitySelect').value,
        trend_ids: [...$('trendPick').querySelectorAll('input:checked')].map((x) => x.value),
      });
      $('consentCheck').checked = false;
      if (result.queued) toast(`Added to the render queue, position ${result.queued}`);
      await openJob(result.job);
      emit('showagents');
    } catch (error) { $('assembleError').textContent = error.message; }
    assembleState();
  });
}

async function newProject() {
  const style = $('styleSelect').value;
  try {
    const result = await post('/api/projects', { files: [...state.picked], format, style, language: $('languageSelect').value });
    for (const s of result.skipped || []) toast(`${s.file}: ${s.reason}`, 'error');
    await openJob(result.job);
  } catch (error) { fail(error); }
}

/* ---------------------------------------------------------------- brand and templates */

function fileButton(label, accept, onFile) {
  const input = el('input', { type: 'file', accept, onchange: (e) => { if (e.target.files[0]) onFile(e.target.files[0]); e.target.value = ''; } });
  return el('label.btn.small.ghost.filebtn', {}, label, input);
}
async function raw(path, file) {
  await api(path, { method: 'POST', headers: { 'Content-Type': 'application/octet-stream' }, body: file });
}

async function loadBrands() {
  try {
    brands = await api('/api/brands');
    const templates = await api('/api/templates');
    $('brandError').textContent = '';
    setBrands(brands);
    $('brandList').replaceChildren(...brands.map((b) => {
      const sw = Object.values(b.colors).map((c) => { const i = el('i'); i.style.background = c; return i; });
      return el('li.card', {}, el('div.card-head', {}, el('b', { text: b.name }), el('span.sw', {}, sw)),
        el('p.hint', { text: `${b.font_family} · logo ${b.logo ? b.logo_position : 'none'}` }),
        el('div.media-actions', {},
          el('button.btn.small', { type: 'button', text: state.tl?.brand === b.id ? 'In use' : 'Use in project', disabled: !state.tl || state.tl.brand === b.id, onclick: () => sendOp({ op: 'set_project', brand: b.id }) }),
          fileButton('Logo', 'image/png,image/jpeg', (f) => raw(`/api/brands/${b.id}/logo`, f).then(loadBrands).catch(fail)),
          fileButton('Font', '.ttf,.otf', (f) => raw(`/api/brands/${b.id}/font?name=${enc(f.name)}`, f).then(() => { toast('Font added to the brand kit'); loadBrands(); }).catch(fail))));
    }));
    if (!brands.length) $('brandList').append(el('li.empty', {}, el('p', { text: 'No brand kits yet. A kit holds your colours, font and logo.' })));
    $('templateList').replaceChildren(...templates.map((t) => el('li.card', {},
      el('div.card-head', {}, el('b', { text: t.name }), el('span.chip', { text: t.format })),
      el('p.hint', { text: `${t.style} · ${t.text?.length || 0} title(s)` }),
      el('div.media-actions', {}, el('button.btn.small', { type: 'button', text: 'Apply to project', disabled: !state.tl, onclick: async () => {
        try {
          const meta = state.tl.meta;
          const r = await post(`/api/templates/${t.id}/apply`, { job: state.job, values: { hook: meta.hook, cta: meta.cta } });
          setTimeline(r.timeline);
          emit('userop');
          toast(r.skipped?.length ? `Applied. Skipped: ${r.skipped.join('; ')}` : 'Template applied');
        } catch (error) { fail(error); }
      } })))));
    if (!templates.length) $('templateList').append(el('li.empty', {}, el('p', { text: 'Save a finished project as a template to reuse its look and titles.' })));
  } catch (error) {
    $('brandError').textContent = error.message;
  }
}

function setupBrand() {
  $('brandForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await post('/api/brands', { name: $('brandName').value, logo_position: $('brandLogoPos').value,
        colors: { primary: $('brandPrimary').value, secondary: $('brandSecondary').value, text: $('brandText').value, background: $('brandBackground').value } });
      $('brandName').value = '';
      await loadBrands();
    } catch (error) { $('brandError').textContent = error.message; }
  });
  $('templateForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    if (!state.job || !state.tl) { toast('Open a project before saving a template'); return; }
    try {
      await post('/api/templates', { job: state.job, name: $('templateName').value });
      $('templateName').value = '';
      await loadBrands();
    } catch (error) { $('brandError').textContent = error.message; }
  });
}

/* ---------------------------------------------------------------- trends */

async function loadTrends(selectId) {
  try {
    const list = await api('/api/trends');
    const current = selectId || $('trendSelect').value;
    $('trendSelect').replaceChildren(el('option', { value: '', text: list.length ? 'Choose a report' : 'No reports yet' }),
      ...list.map((r) => el('option', { value: r.id, text: `${r.niche} · ${r.country}/${r.language} (${r.evidence})`, selected: r.id === current })));
    $('trendPick').hidden = !list.length;
    const checked = new Set([...$('trendPick').querySelectorAll('input:checked')].map((x) => x.value));
    $('trendPick').replaceChildren($('trendPick').querySelector('legend'), ...list.map((r) => el('label.check', {},
      el('input', { type: 'checkbox', value: r.id, checked: checked.has(r.id) }), ` ${r.niche} (${r.status})`)));
    await showTrend();
  } catch (error) { $('trendError').textContent = error.message; }
}

async function showTrend() {
  const id = $('trendSelect').value;
  $('evidenceFold').hidden = !id;
  if (!id) { $('trendDetail').replaceChildren(); return; }
  const r = await api(`/api/trends/${id}`);
  const evidence = r.evidence.map((ev) => el('li.card', {},
    el('div.card-head', {}, el('b', { text: ev.pattern }), el(`span.conf.${ev.confidence}`, { text: `${ev.confidence} confidence` })),
    el('p.hint', { text: `Observed ${ev.observed_on} · ${ev.source_type}${ev.stale ? ' · stale' : ''} · added by ${ev.added_by}` }),
    /^https?:/i.test(ev.url) ? el('a', { href: ev.url, target: '_blank', rel: 'noreferrer noopener', text: ev.url }) : el('span.mono', { text: ev.url })));
  const patterns = (r.patterns || []).map((p) => el('li.card', {},
    el('div.card-head', {}, el('b', { text: p.name }), el(`span.conf.${p.confidence}`, { text: `${p.confidence} confidence` })),
    el('p', { text: p.description }),
    el('p.hint', { text: `Seen ${p.first_seen || 'n/a'} to ${p.last_seen || 'n/a'} · ${p.supporting_evidence.length} source(s)` })));
  $('trendDetail').replaceChildren(
    el('div.trend-head', {}, el(`span.status.${r.status}`, { text: r.status }), el('span.hint', { text: r.audience }),
      el('a.btn.small.ghost', { href: `/api/trends/${id}/markdown`, target: '_blank', rel: 'noreferrer', text: 'Markdown' })),
    el('p.disclaimer', { text: `${r.disclaimer} ${r.music_policy}` }),
    el('ul.cards', {}, patterns, evidence),
    el('ul.limits', {}, (r.limitations || []).map((t) => el('li', { text: t }))));
}

function setupTrends() {
  $('trendSelect').addEventListener('change', () => showTrend().catch(fail));
  $('evDate').max = new Date().toISOString().slice(0, 10);
  $('trendForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      const report = await post('/api/trends', { niche: $('trNiche').value, country: $('trCountry').value, language: $('trLanguage').value, audience: $('trAudience').value });
      $('trendError').textContent = '';
      await loadTrends(report.id);
    } catch (error) { $('trendError').textContent = error.message; }
  });
  $('evidenceForm').addEventListener('submit', async (e) => {
    e.preventDefault();
    try {
      await post(`/api/trends/${$('trendSelect').value}/evidence`, { url: $('evUrl').value, observed_on: $('evDate').value, pattern: $('evPattern').value, source_type: $('evType').value, confidence: $('evConfidence').value });
      $('evUrl').value = '';
      $('evPattern').value = '';
      $('trendError').textContent = '';
      await loadTrends();
    } catch (error) { $('trendError').textContent = error.message; }
  });
}

export function showSection(name) {
  for (const tab of $('libraryPanel').querySelectorAll('[data-lib]')) tab.setAttribute('aria-selected', String(tab.dataset.lib === name));
  for (const body of $('libraryPanel').querySelectorAll('[data-libbody]')) body.hidden = body.dataset.libbody !== name;
  if (name === 'brand') loadBrands();
  if (name === 'trends') loadTrends();
}

export function init(open) {
  openJob = open;
  $('uploadInput').addEventListener('change', (e) => { upload([...e.target.files]); e.target.value = ''; });
  // Files can be dropped anywhere, not only on the small box.
  const carriesFiles = (e) => [...(e.dataTransfer?.types || [])].includes('Files');
  addEventListener('dragover', (e) => { e.preventDefault(); if (carriesFiles(e)) document.body.classList.add('dropping'); });
  addEventListener('dragleave', (e) => { if (!e.relatedTarget) document.body.classList.remove('dropping'); });
  addEventListener('drop', (e) => {
    e.preventDefault();
    document.body.classList.remove('dropping');
    const files = [...(e.dataTransfer?.files || [])];
    if (files.length) { showSection('media'); upload(files); }
  });
  for (const tab of $('libraryPanel').querySelectorAll('[data-lib]')) tab.addEventListener('click', () => showSection(tab.dataset.lib));
  $('newProjectBtn').addEventListener('click', newProject);
  $('makeBtn').addEventListener('click', () => { showSection('assemble'); $('briefInput').focus(); });
  setupAssemble();
  setupBrand();
  setupTrends();
  on('media', drawMedia);
  let hadTimeline = false;
  let brand = null;
  on('timeline', ({ tl }) => {
    if (!!tl !== hadTimeline) { hadTimeline = !!tl; drawMedia(); }
    if (tl && tl.brand !== brand) { brand = tl.brand; if (brands.length) loadBrands(); }
  });
  loadBrands();
  loadTrends();
  drawMedia();
}
