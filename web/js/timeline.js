/* Multi-track timeline: rendering, direct manipulation (server ops only) and FLIP animation. */
import { $, el, clamp, round, timecode, seconds, reducedMotion } from './util.js';
import { itemDuration, videoLayout, duration, find, span, speedOf } from './model.js';
import { state, on, emit, select, seek, sendOp, mediaInfo, lockReason, toast } from './store.js';
import { waveform, sprite, sizeCanvas, drawFilmstrip, drawWave } from './assets.js';

const scroll = () => $('tlScroll');
const content = () => $('tlContent');
let pps = 60;
let userZoomed = false;
let snapping = true;
let dragging = false;
let pendingRender = false;

export const laneFor = (track) => content().querySelector(`.lane[data-track="${track}"]`);
export const itemNode = (id) => content().querySelector(`.item[data-id="${id}"]`);
export const xOf = (t) => t * pps;
export const junctionNode = (id) => content().querySelector(`.junction[data-for="${id}"]`);

const sliderToPps = (v) => 6 * 2 ** (v / 16);
const ppsToSlider = (p) => clamp(Math.log2(p / 6) * 16, 0, 100);

export function fit() {
  const total = duration(state.tl);
  const width = scroll().clientWidth - 48;
  // Phones keep a minimum scale so clips stay large enough to touch; the lane scrolls instead.
  const min = matchMedia('(max-width: 767px)').matches ? 56 : 6;
  pps = clamp(total ? width / total : 60, min, 400);
  userZoomed = false;
  $('zoomRange').value = String(ppsToSlider(pps));
  render();
}

function zoomTo(next, anchorX) {
  const box = scroll().getBoundingClientRect();
  const x = anchorX ?? box.width / 2;
  const t = (scroll().scrollLeft + x) / pps;
  pps = clamp(next, 6, 400);
  userZoomed = true;
  $('zoomRange').value = String(ppsToSlider(pps));
  render();
  scroll().scrollLeft = t * pps - x;
}

function ruler(width) {
  const node = $('ruler');
  node.replaceChildren();
  const steps = [0.1, 0.5, 1, 2, 5, 10, 15, 30, 60, 120];
  const major = steps.find((s) => s * pps >= 72) || 120;
  const minor = major / (major * pps >= 120 ? 5 : 2);
  const end = width / pps;
  for (let i = 0; i * minor <= end; i += 1) {
    const t = i * minor;
    const isMajor = Math.abs(t / major - Math.round(t / major)) < 1e-6;
    const tick = el('i', { class: isMajor ? 'tick major' : 'tick', style: { left: `${t * pps}px` } });
    if (isMajor) tick.append(el('span', { text: major < 1 ? `${t.toFixed(1)}s` : `${Math.floor(t / 60)}:${String(Math.round(t % 60)).padStart(2, '0')}` }));
    node.append(tick);
  }
}

function labelFor(track, it) {
  if (track === 'text' || track === 'captions') return it.text;
  return it.file;
}

function makeItem(track, it, start, end) {
  const width = Math.max(4, (end - start) * pps);
  const node = el(`div.item.t-${track}`, {
    tabindex: '0', role: 'button', dataset: { id: it.id, track },
    'aria-label': `${track} item ${labelFor(track, it)}, ${seconds(start)} to ${seconds(end)}`,
    'aria-pressed': String(state.selection === it.id),
    style: { left: `${start * pps}px`, width: `${width}px` },
  });
  if (state.selection === it.id) node.classList.add('selected');
  if (track === 'video' || track === 'overlay') node.append(el('canvas.film', { 'aria-hidden': 'true' }));
  if (track === 'audio') node.append(el('canvas.wave', { 'aria-hidden': 'true' }));
  const label = el('span.label', { text: labelFor(track, it) });
  const overlap = track === 'video' && it.transition && it.transition.type !== 'cut' ? (it.transition.duration * pps) / 2 : 0;
  if (track === 'video' && state.tl.tracks.video[0] !== it) label.style.left = `${overlap + 14}px`;
  node.append(label);
  const tags = [];
  if (track === 'video') {
    if (it.ramp) tags.push(`${it.ramp.from}→${it.ramp.to}×`);
    else if (speedOf(it) !== 1) tags.push(`${speedOf(it)}×`);
    if (it.effect && it.effect !== 'none') tags.push(it.effect);
    if (it.mute) tags.push('muted');
  }
  if (track === 'overlay') tags.push(it.layout);
  if (tags.length) node.append(el('span.tags', {}, tags.map((t) => el('em', { text: t }))));
  const times = new Set(Object.values(it.keyframes || {}).flat().map((k) => k.t));
  for (const t of times) node.append(el('i.kf', { title: `Keyframe at ${seconds(t)}`, style: { left: `${clamp(t * pps, 4, width - 4)}px` } }));
  node.append(el('b.handle.left', { dataset: { edge: 'left' } }), el('b.handle.right', { dataset: { edge: 'right' } }));
  return node;
}

export function paint() {
  const tl = state.tl;
  if (!tl) return;
  for (const node of content().querySelectorAll('.item.t-video, .item.t-overlay, .item.t-audio, .wavecell')) {
    const found = find(tl, node.dataset.id || node.dataset.link);
    const canvas = node.querySelector('canvas');
    if (!found || !canvas) continue;
    const { item } = found;
    const width = parseFloat(node.style.width);
    const height = node.clientHeight || 40;
    const ctx = sizeCanvas(canvas, width, height);
    const info = mediaInfo(item.file);
    if (node.classList.contains('wavecell')) {
      const measured = state.renderedWaves.get(item.id);
      if (measured && measured.length) {
        drawWave(ctx, measured, 1, width, height, 0, measured.length, '#d4f25a');
        node.classList.add('rendered');
      } else {
        const w = waveform(item.file, paint);
        if (w.peaks?.length) drawWave(ctx, w.peaks, w.rate, width, height, item.in, item.out, item.mute ? '#4b4f5e' : '#7d86a8');
      }
    } else if (node.classList.contains('t-audio')) {
      const w = waveform(item.file, paint);
      if (w.peaks?.length) drawWave(ctx, w.peaks, w.rate, width, height, item.in, item.out, '#a4dfd6');
    } else if (info) {
      const s = sprite(item.file, info.kind, paint);
      if (s) drawFilmstrip(ctx, s, width, height, item.in, item.out, info.duration || 1);
    }
  }
}

export function render() {
  if (dragging) { pendingRender = true; return; }
  const tl = state.tl;
  const total = duration(tl);
  const width = Math.max(scroll().clientWidth, total * pps + 160);
  content().style.width = `${width}px`;
  ruler(width);
  for (const lane of content().querySelectorAll('.lane')) lane.replaceChildren();
  const items = tl ? Object.values(tl.tracks).reduce((n, list) => n + list.length, 0) : 0;
  $('tlEmpty').hidden = items > 0;
  if (tl) {
    const layout = videoLayout(tl);
    tl.tracks.video.forEach((it, i) => {
      const [a, b] = layout[i];
      laneFor('video').append(makeItem('video', it, a, b));
      const cell = el('div.wavecell', { dataset: { link: it.id }, style: { left: `${a * pps}px`, width: `${Math.max(4, (b - a) * pps)}px` } }, el('canvas'));
      laneFor('wave').append(cell);
      if (i > 0) {
        const tr = it.transition || { type: 'cut', duration: 0 };
        const cut = tr.type === 'cut';
        const x = (a + (cut ? 0 : tr.duration / 2)) * pps;
        laneFor('video').append(el(`button.junction${cut ? '.cut' : ''}`, {
          dataset: { for: it.id }, style: { left: `${x}px` },
          title: cut ? 'Cut. Click to add a transition' : `${tr.type} ${tr.duration}s`,
          'aria-label': `Transition before clip ${i + 1}: ${tr.type}`,
          onclick: () => { select(it.id, { focus: 'transition', user: true }); emit('inspect', 'transition'); },
        }, el('span', { text: cut ? '+' : '⧓' })));
      }
    });
    for (const track of ['overlay', 'text', 'captions', 'audio']) {
      // Items that overlap in time share the lane as stacked rows, so none is hidden.
      const rows = [];
      const placed = tl.tracks[track].map((it, i) => [it, ...span(tl, track, i)]).sort((x, y) => x[1] - y[1]).map(([it, a, b]) => {
        let row = rows.findIndex((end) => end <= a + 0.001);
        if (row < 0) row = rows.push(0) - 1;
        rows[row] = b;
        return [it, a, b, row];
      });
      for (const [it, a, b, row] of placed) {
        const node = makeItem(track, it, a, b);
        if (rows.length > 1) {
          Object.assign(node.style, { top: `calc(${(row / rows.length) * 100}% + 1px)`, bottom: 'auto', height: `calc(${100 / rows.length}% - 2px)` });
          node.classList.add('stacked');
        }
        laneFor(track).append(node);
      }
    }
  }
  paint();
  playhead();
  const sel = find(tl, state.selection);
  const locked = !!lockReason();
  $('deleteBtn').disabled = !sel || locked;
  $('splitBtn').disabled = !tl?.tracks.video.length || locked;
  $('addTextBtn').disabled = !tl || locked;
  $('tlInfo').textContent = tl ? `${tl.tracks.video.length} clips · ${seconds(total)} · v${tl.version}` : '';
}

function playhead(meta = {}) {
  const x = state.playhead * pps;
  $('playhead').style.transform = `translateX(${x}px)`;
  if (meta.follow) {
    const view = scroll();
    if (x > view.scrollLeft + view.clientWidth - 40 || x < view.scrollLeft) view.scrollLeft = Math.max(0, x - 80);
  }
}

/* ---------------------------------------------------------------- animation */

export function snapshot() {
  const rects = new Map();
  for (const node of content().querySelectorAll('.item')) rects.set(node.dataset.id, { box: node.getBoundingClientRect(), node });
  return rects;
}

/** FLIP from a previous snapshot; plays the operation that actually happened. */
export function animateDiff(before, op, ms) {
  if (reducedMotion() || !op) return;
  const ease = 'cubic-bezier(.2,.8,.2,1)';
  const timing = { duration: ms, easing: ease };
  const seen = new Set();
  let captionIndex = 0;
  for (const node of content().querySelectorAll('.item')) {
    const id = node.dataset.id;
    seen.add(id);
    const old = before.get(id);
    const now = node.getBoundingClientRect();
    if (op.op === 'set_captions' && node.dataset.track === 'captions') {
      node.animate([{ opacity: 0, transform: 'translateY(-14px)' }, { opacity: 1, transform: 'none' }],
        { duration: ms, delay: Math.min(captionIndex++ * 45, 900), easing: ease, fill: 'backwards' });
    } else if (!old) {
      const split = op.op === 'split_clip' && id === op.new_id;
      node.animate(split
        ? [{ transform: 'translateX(-10px)', opacity: 0.4 }, { transform: 'translateX(6px)', offset: 0.6 }, { transform: 'none', opacity: 1 }]
        : [{ opacity: 0, transform: 'translateY(-18px) scaleX(.2)' }, { opacity: 1, transform: 'none' }], { ...timing, fill: 'backwards' });
    } else {
      const dx = old.box.left - now.left;
      const sx = old.box.width / Math.max(1, now.width);
      if (Math.abs(dx) > 1 || Math.abs(sx - 1) > 0.005) {
        node.animate([{ transformOrigin: '0 50%', transform: `translateX(${dx}px) scaleX(${sx})` }, { transformOrigin: '0 50%', transform: 'none' }], timing);
      }
    }
  }
  const lane = content().getBoundingClientRect();
  for (const [id, old] of before) {
    if (seen.has(id) || !['delete_item', 'undo', 'redo'].includes(op.op)) continue;
    const ghost = old.node;
    ghost.classList.add('ghost');
    Object.assign(ghost.style, { left: `${old.box.left - lane.left}px`, top: `${old.box.top - lane.top}px`, height: `${old.box.height}px` });
    content().append(ghost);
    ghost.animate([{ opacity: 1, transform: 'none' }, { opacity: 0, transform: 'scaleX(.05)' }], timing).finished.finally(() => ghost.remove());
  }
  if (op.op === 'split_clip') {
    const second = itemNode(op.new_id);
    if (second) {
      const blade = el('i.blade', { style: { left: `${parseFloat(second.style.left)}px` } });
      laneFor('video').append(blade);
      blade.animate([{ transform: 'scaleY(0)', opacity: 1 }, { transform: 'scaleY(1.25)', opacity: 1, offset: 0.55 }, { transform: 'scaleY(1.25)', opacity: 0 }], timing).finished.finally(() => blade.remove());
    }
  }
  const pop = [{ transform: 'translate(-50%,-50%) scale(.2)' }, { transform: 'translate(-50%,-50%) scale(1.7)', offset: 0.55 }, { transform: 'translate(-50%,-50%) scale(1)' }];
  if (op.op === 'set_transition') junctionNode(op.id)?.animate(pop, timing);
  const node = op.id ? itemNode(op.id) : null;
  if (!node) return;
  if (op.op === 'set_effect' || op.op === 'set_audio') {
    node.querySelector('.tags')?.animate([{ transform: 'scale(.3)', opacity: 0 }, { transform: 'scale(1.25)', offset: 0.6 }, { transform: 'none', opacity: 1 }], timing);
  } else if (op.op === 'set_keyframes') {
    node.querySelectorAll('.kf').forEach((k, i) => k.animate([{ translate: '0 -22px', opacity: 0 }, { translate: '0 0', opacity: 1 }], { ...timing, delay: i * 70, fill: 'backwards' }));
  } else if (op.op === 'trim_clip') {
    node.animate([{ boxShadow: '0 0 0 2px var(--actor, var(--accent))' }, { boxShadow: '0 0 0 0 transparent' }], { duration: ms * 1.6 });
  } else if (op.op === 'add_text' || op.op === 'edit_text') {
    const label = node.querySelector('.label');
    const text = label.textContent;
    const start = performance.now();
    const step = (now) => {
      const p = Math.min(1, (now - start) / ms);
      label.textContent = text.slice(0, Math.ceil(text.length * p));
      if (p < 1 && label.isConnected) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  }
}

/* ---------------------------------------------------------------- interaction */

const timeAt = (clientX) => (clientX - content().getBoundingClientRect().left) / pps;

function snapPoints(exclude) {
  const points = [0, state.playhead];
  if (!state.tl) return points;
  for (const [track, items] of Object.entries(state.tl.tracks)) {
    items.forEach((it, i) => { if (it.id !== exclude) points.push(...span(state.tl, track, i)); });
  }
  return points;
}
function snap(t, points) {
  if (!snapping) { $('snapline').hidden = true; return t; }
  let best = t;
  let distance = 8 / pps;
  for (const p of points) if (Math.abs(p - t) < distance) { distance = Math.abs(p - t); best = p; }
  $('snapline').hidden = best === t;
  $('snapline').style.transform = `translateX(${best * pps}px)`;
  return best;
}

/** Edge drag on a media item: timeline delta -> source in/out (speed aware). */
function trimValues(track, item, edge, delta) {
  const speed = track === 'video' ? speedOf(item) : 1;
  const info = mediaInfo(item.file);
  const max = info?.kind === 'image' ? 3600 : info?.duration ?? item.out;
  if (edge === 'left') return { in: round(clamp(item.in + delta * speed, 0, item.out - 0.1)), out: item.out };
  return { in: item.in, out: Math.floor(clamp(item.out + delta * speed, item.in + 0.1, max) * 1000) / 1000 };
}

function drag(event, { move, end, cancel }) {
  dragging = true;
  const startX = event.clientX;
  let moved = false;
  const tip = el('div.dragtip');
  document.body.append(tip);
  const onMove = (e) => {
    if (e.pointerId !== event.pointerId) return;
    if (!moved && Math.abs(e.clientX - startX) < 4) return;
    moved = true;
    const text = move((e.clientX - startX) / pps, e);
    tip.textContent = text || '';
    tip.style.transform = `translate(${e.clientX + 12}px, ${e.clientY - 34}px)`;
    tip.hidden = !text;
  };
  const done = async (e) => {
    if (e.pointerId !== event.pointerId) return;
    removeEventListener('pointermove', onMove);
    removeEventListener('pointerup', done);
    removeEventListener('pointercancel', done);
    tip.remove();
    $('snapline').hidden = true;
    const commit = moved && e.type === 'pointerup' ? end() : null;
    dragging = false;
    if (commit) { await commit; if (pendingRender) { pendingRender = false; render(); } else render(); }
    else if (moved) { cancel?.(); pendingRender = false; render(); }
    else if (pendingRender) { pendingRender = false; render(); }
  };
  addEventListener('pointermove', onMove);
  addEventListener('pointerup', done);
  addEventListener('pointercancel', done);
}

function startItemDrag(event, node, edge) {
  const found = find(state.tl, node.dataset.id);
  if (!found) return;
  const { track, index, item } = found;
  const [start, end] = span(state.tl, track, index);
  const points = snapPoints(item.id);
  const original = { left: node.style.left, width: node.style.width };
  let result = null;
  if (lockReason()) { toast(`${lockReason()}. Editing is paused.`); return; }

  if (edge) {
    drag(event, {
      move(delta) {
        const edgeTime = snap((edge === 'left' ? start : end) + delta, points);
        const d = edgeTime - (edge === 'left' ? start : end);
        if (track === 'text' || track === 'captions') {
          const a = edge === 'left' ? clamp(start + d, 0, end - 0.2) : start;
          const b = edge === 'right' ? Math.max(end + d, start + 0.2) : end;
          result = track === 'text'
            ? { op: 'edit_text', id: item.id, start: round(a), duration: round(b - a) }
            : { op: 'edit_text', id: item.id, start: round(a), end: round(b) };
          node.style.left = `${a * pps}px`;
          node.style.width = `${(b - a) * pps}px`;
          return `${seconds(a)} – ${seconds(b)}`;
        }
        const v = trimValues(track, item, edge, d);
        result = { op: 'trim_clip', id: item.id, in: v.in, out: v.out };
        const length = (v.out - v.in) / (track === 'video' ? speedOf(item) : 1);
        const shift = edge === 'left' ? (end - start) - length : 0;
        node.style.left = `${(start + (track === 'video' ? 0 : shift)) * pps}px`;
        node.style.width = `${length * pps}px`;
        return `in ${seconds(v.in)}  out ${seconds(v.out)}`;
      },
      end: () => {
        if (!result) return null;
        // A left-edge trim of a free item keeps its right edge in place: trim, then move.
        if (edge === 'left' && (track === 'overlay' || track === 'audio')) {
          const newStart = Math.max(0, round(end - (result.out - result.in)));
          return sendOp(result).then((ok) => ok && sendOp({ op: 'move_clip', id: item.id, start: newStart }));
        }
        return sendOp(result);
      },
    });
    return;
  }

  drag(event, {
    move(delta) {
      node.classList.add('dragging');
      if (track === 'video') {
        node.style.transform = `translateX(${delta * pps}px)`;
        const center = (start + end) / 2 + delta;
        const to = videoLayout(state.tl).filter((r, i) => i !== index && (r[0] + r[1]) / 2 < center).length;
        result = to === index ? null : { op: 'move_clip', id: item.id, index: to };
        return `position ${to + 1}`;
      }
      let a = start + delta;
      const snapped = snap(a, points);
      a = snapped !== a ? snapped : snap(a + (end - start), points) - (end - start);
      a = round(Math.max(0, a));
      node.style.left = `${a * pps}px`;
      result = { op: 'move_clip', id: item.id, start: a };
      return `start ${seconds(a)}`;
    },
    end: () => (result ? sendOp(result) : null),
    cancel: () => Object.assign(node.style, original),
  });
}

function scrub(event) {
  seek(snapping ? snap(timeAt(event.clientX), snapPoints()) : timeAt(event.clientX), { user: true });
  drag(event, {
    move: (_, e) => { seek(snap(timeAt(e.clientX), snapPoints().filter((p) => p !== state.playhead)), { user: true }); return timecode(state.playhead); },
    end: () => null,
  });
}

export function splitAtPlayhead() {
  const tl = state.tl;
  if (!tl) return null;
  const layout = videoLayout(tl);
  const t = state.playhead;
  const inside = (i) => t > layout[i][0] + 0.1 && t < layout[i][1] - 0.1;
  let index = tl.tracks.video.findIndex((it, i) => it.id === state.selection && inside(i));
  if (index < 0) index = tl.tracks.video.findIndex((_, i) => inside(i));
  if (index < 0) { toast('Move the playhead inside a V1 clip to split it.'); return null; }
  return sendOp({ op: 'split_clip', id: tl.tracks.video[index].id, at: round(t - layout[index][0]) });
}
export const deleteSelection = () => (state.selection && find(state.tl, state.selection) ? sendOp({ op: 'delete_item', id: state.selection }) : null);
export const addTextAtPlayhead = () => sendOp({ op: 'add_text', text: 'New title', start: round(state.playhead), duration: 2.5, preset: 'title', position: 'top' });

export function init() {
  content().addEventListener('pointerdown', (event) => {
    if (event.button !== 0 || event.target.closest('.junction')) return;
    const node = event.target.closest('.item');
    if (node) {
      const wasSelected = state.selection === node.dataset.id;
      select(node.dataset.id, { user: true });
      const current = itemNode(node.dataset.id);
      const edge = event.target.dataset.edge;
      // On touch, an unselected item only selects, so the lane can still be panned.
      if (current && (event.pointerType !== 'touch' || wasSelected)) { event.preventDefault(); startItemDrag(event, current, edge); }
      return;
    }
    if (event.target.closest('.ruler, .playhead')) { event.preventDefault(); scrub(event); return; }
    if (event.pointerType !== 'touch') { select(null, { user: true }); scrub(event); }
  });
  content().addEventListener('click', (event) => {
    if (!event.target.closest('.item, .junction')) seek(timeAt(event.clientX), { user: true });
  });
  content().addEventListener('keydown', (event) => {
    const node = event.target.closest('.item');
    if (node && event.key === 'Enter') { select(node.dataset.id, { user: true }); emit('inspect'); }
  });
  scroll().addEventListener('wheel', (event) => {
    if (!event.ctrlKey && !event.metaKey) return;
    event.preventDefault();
    zoomTo(pps * Math.exp(-event.deltaY * 0.0022), event.clientX - scroll().getBoundingClientRect().left);
  }, { passive: false });
  $('zoomRange').addEventListener('input', (e) => zoomTo(sliderToPps(Number(e.target.value))));
  $('fitBtn').addEventListener('click', fit);
  $('snapBtn').addEventListener('click', () => { snapping = !snapping; $('snapBtn').setAttribute('aria-pressed', String(snapping)); });
  $('splitBtn').addEventListener('click', splitAtPlayhead);
  $('deleteBtn').addEventListener('click', deleteSelection);
  $('addTextBtn').addEventListener('click', addTextAtPlayhead);
  on('timeline', ({ previous, tl, event, ms }) => {
    const before = snapshot();
    const fresh = !previous || previous.id !== tl?.id;
    if (fresh) { userZoomed = false; scroll().scrollLeft = 0; fit(); }
    else if (!userZoomed && duration(tl) * pps > scroll().clientWidth - 24) fit();
    else render();
    if (!fresh) animateDiff(before, event?.op, ms || 380);
  });
  on('selection', () => render());
  on('playhead', playhead);
  on('media', () => render());
  let lastWidth = 0;
  new ResizeObserver(() => {
    const width = scroll().clientWidth;
    if (!width || width === lastWidth) return;
    lastWidth = width;
    if (userZoomed) render(); else fit();
  }).observe(scroll());
  render();
}
export const autoFit = () => { if (!userZoomed) fit(); else render(); };
