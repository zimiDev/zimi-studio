/* Inspector: every control commits one timeline op; values shown are the server's. */
import { $, el, round, clamp, seconds, icon } from './util.js';
import { find, span, itemDuration, keyValue, videoLayout } from './model.js';
import { state, on, sendOp, lockReason, mediaInfo, select, seek } from './store.js';
import { thumbUrl } from './assets.js';

let kfProp = 'scale';
let brands = [];
export function setBrands(list) { brands = list; render(); }

const KF = { scale: [0.5, 4, 1], x: [-1, 1, 0], y: [-1, 1, 0], opacity: [0, 1, 1], rotate: [-45, 45, 0] };
const EASES = ['ease-in-out', 'linear', 'ease-in', 'ease-out', 'hold'];

const section = (title, ...body) => el('section.ins-section', {}, el('h3', { text: title }), ...body);
const options = (list, value) => list.map((o) => {
  const [id, label] = Array.isArray(o) ? o : [o, o];
  return el('option', { value: id, text: label, selected: id === value });
});
function select_(label, key, list, value, commit) {
  return el('label.field', {}, el('span', { text: label }),
    el('select', { dataset: { key }, onchange: (e) => commit(e.target.value) }, options(list, value)));
}

/** Numeric field whose label can be dragged horizontally to scrub; commits once on release. */
function number(label, key, value, { min = 0, max = 36000, step = 0.1 }, commit) {
  const input = el('input', { type: 'number', min: String(min), max: String(max), step: 'any', value: String(round(value)), dataset: { key } });
  input.addEventListener('change', () => { if (input.value !== '' && Number.isFinite(Number(input.value))) commit(Number(input.value)); });
  const name = el('span.scrub', { text: label, title: 'Drag to scrub' });
  name.addEventListener('pointerdown', (event) => {
    event.preventDefault();
    const x = event.clientX;
    const start = Number(input.value);
    const move = (e) => { input.value = String(round(clamp(start + Math.round((e.clientX - x) / 4) * step, min, max))); };
    const up = () => {
      removeEventListener('pointermove', move);
      removeEventListener('pointerup', up);
      if (Number(input.value) !== start) commit(Number(input.value));
    };
    addEventListener('pointermove', move);
    addEventListener('pointerup', up);
  });
  return el('label.field', {}, name, input);
}

function textField(label, key, value, commit, { rows = 0, max = 160 } = {}) {
  const input = el(rows ? 'textarea' : 'input', { dataset: { key }, maxlength: String(max), ...(rows ? { rows: String(rows) } : { type: 'text' }) });
  input.value = value ?? '';
  input.addEventListener('change', () => commit(input.value));
  return el('label.field', {}, el('span', { text: label }), input);
}
const check = (label, key, value, commit) => el('label.check', {},
  el('input', { type: 'checkbox', checked: !!value, dataset: { key }, onchange: (e) => commit(e.target.checked) }), ` ${label}`);

function focusBox(item) {
  const info = mediaInfo(item.file);
  const rf = item.reframe || { x: 0.5, y: 0.5, mode: 'center' };
  const marker = el('i', { style: { left: `${rf.x * 100}%`, top: `${rf.y * 100}%` } });
  const box = el('div.focusbox', { tabindex: '0', role: 'slider', 'aria-label': 'Reframe focus point', 'aria-valuetext': `x ${rf.x}, y ${rf.y}`, dataset: { key: 'focus' } }, marker);
  if (info?.width) box.style.aspectRatio = `${info.width} / ${info.height}`;
  box.style.backgroundImage = `url("${thumbUrl(item.file, 1)}")`;
  const commit = (x, y) => sendOp({ op: 'set_reframe', id: item.id, mode: 'manual', x: round(x, 3), y: round(y, 3) });
  box.addEventListener('pointerdown', (event) => {
    event.preventDefault();
    let x = rf.x;
    let y = rf.y;
    const move = (e) => {
      const r = box.getBoundingClientRect();
      x = clamp((e.clientX - r.left) / r.width, 0, 1);
      y = clamp((e.clientY - r.top) / r.height, 0, 1);
      marker.style.left = `${x * 100}%`;
      marker.style.top = `${y * 100}%`;
    };
    const up = () => { removeEventListener('pointermove', move); removeEventListener('pointerup', up); commit(x, y); };
    move(event);
    addEventListener('pointermove', move);
    addEventListener('pointerup', up);
  });
  box.addEventListener('keydown', (e) => {
    const d = { ArrowLeft: [-0.05, 0], ArrowRight: [0.05, 0], ArrowUp: [0, -0.05], ArrowDown: [0, 0.05] }[e.key];
    if (!d) return;
    e.preventDefault();
    e.stopPropagation();
    commit(clamp(rf.x + d[0], 0, 1), clamp(rf.y + d[1], 0, 1));
  });
  return box;
}

function keyframes(item, track, start) {
  const length = track === 'video' ? itemDuration(item) : item.out - item.in;
  const keys = item.keyframes?.[kfProp] || [];
  const [min, max, fallback] = KF[kfProp];
  const local = round(clamp(state.playhead - start, 0, length));
  const commit = (next) => sendOp({ op: 'set_keyframes', id: item.id, prop: kfProp, keys: next.sort((a, b) => a.t - b.t) });
  const rows = keys.map((k, i) => el('li.kfrow', {},
    el('button.kfjump', { type: 'button', text: seconds(k.t), title: 'Move playhead to key', onclick: () => seek(start + k.t, { user: true, follow: true }) }),
    el('input', { type: 'number', step: 'any', value: String(k.v), 'aria-label': `${kfProp} value at ${k.t}s`, dataset: { key: `kf${i}` },
      onchange: (e) => commit(keys.map((x, j) => (j === i ? { ...x, v: clamp(Number(e.target.value), min, max) } : x))) }),
    el('select', { 'aria-label': 'Easing', dataset: { key: `ease${i}` }, onchange: (e) => commit(keys.map((x, j) => (j === i ? { ...x, ease: e.target.value } : x))) }, options(EASES, k.ease)),
    el('button.btn.icon.ghost', { type: 'button', 'aria-label': 'Remove key', text: '×', onclick: () => commit(keys.filter((_, j) => j !== i)) })));
  return section('Keyframes',
    el('div.segmented.small.kfprops', { role: 'radiogroup', 'aria-label': 'Property' }, Object.keys(KF).map((p) => el('button', {
      type: 'button', role: 'radio', 'aria-checked': String(p === kfProp), text: item.keyframes?.[p] ? `${p} •` : p,
      onclick: () => { kfProp = p; render(); } }))),
    el('ul.kflist', {}, rows),
    el('button.btn.small.wide', { type: 'button', dataset: { key: 'addkey' }, onclick: () => {
      const value = round(keyValue(keys, local, fallback));
      commit([...keys.filter((k) => Math.abs(k.t - local) > 0.02), { t: local, v: value, ease: 'ease-in-out' }]);
    } }, `Add ${kfProp} key at playhead`));
}

function mediaItem(found) {
  const { track, index, item } = found;
  const [start] = span(state.tl, track, index);
  const presets = state.caps?.presets || {};
  const set = (patch) => sendOp({ ...patch, id: item.id });
  const out = [];
  out.push(section('Source range', el('div.row', {},
    number('In (s)', 'in', item.in, {}, (v) => set({ op: 'trim_clip', in: v })),
    number('Out (s)', 'out', item.out, {}, (v) => set({ op: 'trim_clip', out: v }))),
    track !== 'video' ? number('Starts at (s)', 'start', item.start, {}, (v) => set({ op: 'move_clip', start: v })) : null));

  if (track === 'video') {
    const ramp = item.ramp;
    if (item.freeze) out.push(section('Freeze frame',
      number('Hold (s)', 'freeze', item.freeze, { min: 0.1, max: 30 }, (v) => set({ op: 'freeze_frame', duration: v }))));
    else out.push(section('Speed',
      ramp ? el('div.row', {},
        number('From ×', 'from', ramp.from, { min: 0.25, max: 4 }, (v) => set({ op: 'set_speed', from: v, to: ramp.to })),
        number('To ×', 'to', ramp.to, { min: 0.25, max: 4 }, (v) => set({ op: 'set_speed', from: ramp.from, to: v })))
        : number('Speed ×', 'speed', item.speed, { min: 0.25, max: 4, step: 0.05 }, (v) => set({ op: 'set_speed', speed: v })),
      check('Ramp between two speeds', 'ramp', !!ramp, (on_) => set(on_ ? { op: 'set_speed', from: item.speed, to: Math.min(4, item.speed * 1.5) } : { op: 'set_speed', speed: 1 })),
      check('Smooth slow motion (visible in renders)', 'smooth', item.smooth, (v) => set({ op: 'set_speed', smooth: v })),
      el('button.btn.small.wide', { type: 'button', dataset: { key: 'freezeat' }, text: 'Freeze frame at playhead', onclick: () => set({ op: 'freeze_frame', at: round(clamp(state.playhead - start, 0.1, itemDuration(item) - 0.1)), duration: 1 }) })));
    if (!item.freeze) out.push(section('Stabilize',
      number('Strength 0–1 (visible in renders)', 'stabilize', item.stabilize || 0, { min: 0, max: 1, step: 0.05 }, (v) => set({ op: 'set_stabilize', strength: v }))));

    const transitions = (presets.transitions || [{ id: 'cut', label: 'cut' }]).map((t) => [t.id, t.label]);
    const effects = (presets.effects || [{ id: 'none', label: 'None' }]).map((t) => [t.id, t.label]);
    const tr = item.transition || { type: 'cut', duration: 0 };
    out.push(section('Look',
      index > 0 ? el('div.row', { dataset: { block: 'transition' } },
        select_('Transition in', 'transition', transitions, tr.type, (v) => set({ op: 'set_transition', type: v, duration: tr.duration || 0.4 })),
        tr.type !== 'cut' ? number('Length (s)', 'trdur', tr.duration, { min: 0.1, max: 2, step: 0.05 }, (v) => set({ op: 'set_transition', type: tr.type, duration: v })) : null) : null,
      select_('Effect (visible in renders)', 'effect', effects, item.effect, (v) => set({ op: 'set_effect', effect: v }))));

    const rf = item.reframe || { mode: 'center', x: 0.5, y: 0.5 };
    out.push(section('Reframe',
      el('div.row', {},
        select_('Focus', 'rfmode', [['center', 'Centre'], ['auto', 'Auto (saliency)'], ['manual', 'Manual']], rf.mode, (v) => set({ op: 'set_reframe', mode: v, x: rf.x, y: rf.y })),
        select_('Fit', 'fit', [['', 'Style default'], ['fill', 'Fill'], ['fit', 'Fit']], item.fit || '', (v) => v && set({ op: 'set_reframe', mode: rf.mode, x: rf.x, y: rf.y, fit: v }))),
      focusBox(item)));
  } else if (track === 'overlay') {
    out.push(section('Overlay', el('p.hint', { text: `Layout: ${item.layout}` })));
    const key = item.key;
    const setKey = (patch) => set({ op: 'set_chroma_key', ...(key || { color: '#00FF00', similarity: 0.12, blend: 0.05 }), ...patch });
    out.push(section('Chroma key',
      check('Remove a background colour (visible in renders)', 'key', !!key, (on_) => (on_ ? setKey({}) : set({ op: 'set_chroma_key', color: null }))),
      key ? el('label.field', {}, el('span', { text: 'Screen colour' }), el('input', { type: 'color', value: key.color.toLowerCase(), dataset: { key: 'keycolor' }, onchange: (e) => setKey({ color: e.target.value }) })) : null,
      key ? el('div.row', {},
        number('Similarity', 'keysim', key.similarity, { min: 0.01, max: 0.5, step: 0.01 }, (v) => setKey({ similarity: v })),
        number('Soft edge', 'keyblend', key.blend, { min: 0, max: 0.5, step: 0.01 }, (v) => setKey({ blend: v }))) : null));
  }
  if (track !== 'audio') out.push(keyframes(item, track, start));
  out.push(section('Audio',
    number('Volume', 'volume', item.volume ?? 1, { min: 0, max: 2, step: 0.05 }, (v) => set({ op: 'set_audio', volume: v })),
    check('Muted', 'mute', item.mute, (v) => set({ op: 'set_audio', mute: v })),
    track === 'video' && !item.ramp && !item.freeze ? el('div.row', {},
      number('Sound leads (s, J cut)', 'lead', item.lead || 0, { min: 0, max: 5 }, (v) => set({ op: 'set_audio_offset', lead: v })),
      number('Sound trails (s, L cut)', 'tail', item.tail || 0, { min: 0, max: 5 }, (v) => set({ op: 'set_audio_offset', tail: v }))) : null));
  return out;
}

function textItem({ item }) {
  const presets = (state.caps?.presets?.text_presets || [{ id: 'title', label: 'Title' }]).map((t) => [t.id, t.label]);
  const set = (patch) => sendOp({ op: 'edit_text', id: item.id, ...patch });
  return [section('Text',
    textField('Text', 'text', item.text, (v) => set({ text: v }), { rows: 2 }),
    select_('Preset', 'preset', presets, item.preset, (v) => set({ preset: v })),
    select_('Position', 'position', ['top', 'center', 'lower', 'bottom'], item.position, (v) => set({ position: v })),
    el('div.row', {},
      number('Start (s)', 'start', item.start, {}, (v) => set({ start: v })),
      number('Length (s)', 'dur', item.duration, { min: 0.2, max: 60 }, (v) => set({ duration: v }))))];
}

function captionList(tl) {
  if (!tl.tracks.captions.length) return section('Captions', el('p.hint', { text: 'No captions on this timeline. Assemble with local transcription to create timed captions.' }));
  return section(`Captions (${tl.tracks.captions.length})`, el('ol.caplist', {}, tl.tracks.captions.map((c) => {
    const set = (patch) => sendOp({ op: 'edit_text', id: c.id, ...patch });
    const time = (key) => el('input', { type: 'number', step: 'any', value: String(c[key]), 'aria-label': `Caption ${key}`, dataset: { key: `${c.id}-${key}` }, onchange: (e) => set({ [key]: Number(e.target.value) }) });
    const text = el('textarea', { rows: '2', maxlength: '200', 'aria-label': 'Caption text', dataset: { key: `${c.id}-text` }, onchange: (e) => set({ text: e.target.value }) });
    text.value = c.text;
    return el(`li${state.selection === c.id ? '.selected' : ''}`, { onfocusin: () => select(c.id) },
      el('div.captimes', {}, time('start'), time('end'),
        el('button.btn.icon.ghost', { type: 'button', 'aria-label': 'Delete caption', text: '×', onclick: () => sendOp({ op: 'delete_item', id: c.id }) })),
      text);
  })));
}

function project(tl) {
  const presets = state.caps?.presets || {};
  const set = (patch) => sendOp({ op: 'set_project', ...patch });
  const meta = (patch) => sendOp({ op: 'set_meta', ...patch });
  const m = tl.meta;
  const am = tl.audio_master;
  return [
    section('Project',
      select_('Style', 'style', state.styles.map((s) => [s.id, s.name]), tl.style, (v) => set({ style: v })),
      select_('Format', 'format', Object.keys(state.caps?.formats || { '9:16': 1 }), tl.format, (v) => set({ format: v })),
      select_('Caption style', 'capstyle', [['', 'Style default'], ...(presets.caption_presets || []).map((c) => [c.id, c.label])], tl.caption_style || '', (v) => set({ caption_style: v || null })),
      select_('Brand kit', 'brand', [['', 'None'], ...brands.map((b) => [b.id, b.name])], tl.brand || '', (v) => set({ brand: v || null }))),
    section('Master audio',
      number('Loudness target (LUFS)', 'lufs', am.target_lufs, { min: -24, max: -9, step: 0.5 }, (v) => set({ target_lufs: v })),
      check('Noise reduction', 'denoise', am.denoise, (v) => set({ denoise: v })),
      check('Voice enhancement', 'voice', am.voice, (v) => set({ voice: v })),
      check('Duck music under speech', 'duck', am.duck, (v) => set({ duck: v }))),
    section('Publishing copy',
      textField('Hook', 'hook', m.hook, (v) => meta({ hook: v })),
      textField('Post caption', 'post', m.post_caption, (v) => meta({ post_caption: v }), { rows: 4, max: 2200 }),
      textField('Call to action', 'cta', m.cta, (v) => meta({ cta: v })),
      el('div.row', {},
        number('Cover time (s)', 'covert', m.cover_time ?? 0, {}, (v) => meta({ cover_time: v })),
        el('button.btn.small', { type: 'button', text: 'Use playhead', onclick: () => meta({ cover_time: round(state.playhead) }) })),
      textField('Cover text', 'covertext', m.cover_text, (v) => meta({ cover_text: v }), { max: 120 })),
    captionList(tl),
  ];
}

export function render() {
  const root = $('inspector');
  const tl = state.tl;
  const active = root.contains(document.activeElement) ? document.activeElement.dataset.key : null;
  const scroller = root.parentElement;
  const scrollTop = scroller.scrollTop;
  if (!tl) {
    root.replaceChildren(el('div.empty', {}, el('b', { text: 'Nothing to inspect yet' }), el('p', { text: 'Open or create a project. Select a timeline item to edit its timing, look and sound.' })));
    return;
  }
  const found = find(tl, state.selection);
  const header = el('header.ins-head', {},
    el('div', {}, el('span.kicker', { text: found ? `${found.track} item` : 'Project settings' }),
      el('h2', { text: found ? (found.item.file || found.item.text) : `${tl.format} · ${tl.style}` })),
    found ? el('button.btn.small.ghost', { type: 'button', text: 'Project', onclick: () => select(null) }) : null);
  let body;
  if (!found) body = project(tl);
  else if (found.track === 'text') body = textItem(found);
  else if (found.track === 'captions') body = [captionList(tl)];
  else body = mediaItem(found);
  const fields = el('fieldset.ins-body', { disabled: !!lockReason() }, body);
  root.replaceChildren(header, lockReason() ? el('p.locked', { text: `${lockReason()}. Editing is paused.` }) : '', fields);
  scroller.scrollTop = scrollTop;
  if (active) root.querySelector(`[data-key="${active}"]`)?.focus({ preventScroll: true });
}

export function init() {
  on('timeline', render);
  on('selection', () => { $('inspector').parentElement.scrollTop = 0; render(); });
  on('media', render);
  on('detail', render);
  on('oprejected', render);
  render();
}
