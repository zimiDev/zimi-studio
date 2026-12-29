/* Program monitor. "Live proxy" sequences the source files in the browser and is approximate;
   "Rendered" and "Accurate frame" show what FFmpeg actually produced. */
import { $, el, clamp, timecode, icon, fail } from './util.js';
import { videoLayout, duration, sourceTime, rateAt, keyValue, itemDuration, find } from './model.js';
import { state, on, emit, seek, mediaInfo } from './store.js';

const FORMATS = { '9:16': [9, 16], '16:9': [16, 9], '1:1': [1, 1], '4:5': [4, 5] };
const slots = [];
const overlays = new Map();
const audios = new Map();
let mode = 'live';
let loop = false;
let muted = false;
let last = 0;
let frameShown = false;
let renderedName = '';
let renderedOffset = null; // timeline time of the rendered file's first frame; null = not synced

const url = (file) => `/api/source/${encodeURIComponent(file)}`;

function sizeStage() {
  const wrap = $('stageWrap');
  const [w, h] = FORMATS[state.tl?.format || '9:16'];
  const W = wrap.clientWidth - 24;
  const H = wrap.clientHeight - 24;
  if (W <= 0 || H <= 0) return;
  const scale = Math.min(W / w, H / h);
  const stage = $('stage');
  stage.style.width = `${Math.round(w * scale)}px`;
  stage.style.height = `${Math.round(h * scale)}px`;
  stage.style.setProperty('--u', `${Math.round(w * scale) / 100}px`);
}

function sync(media, want, playing, rate) {
  if (!media.duration && media.readyState < 1) return;
  const target = clamp(want, 0, Math.max(0, (media.duration || want) - 0.03));
  if (Math.abs(media.currentTime - target) > (playing ? 0.3 : 0.02) && !media.seeking) media.currentTime = target;
  if (playing) {
    if (media.playbackRate !== rate) media.playbackRate = rate;
    if (media.paused) media.play().catch(() => {});
  } else if (!media.paused) media.pause();
}

function place(node, item, u) {
  const style = state.tl.style;
  const fit = item.fit || state.caps?.presets?.styles?.[style]?.fit || 'fill';
  const rf = item.reframe || { mode: 'center', x: 0.5, y: 0.5 };
  node.style.objectFit = fit === 'fit' ? 'contain' : 'cover';
  node.style.objectPosition = rf.mode === 'center' ? '50% 50%' : `${rf.x * 100}% ${rf.y * 100}%`;
  const k = item.keyframes || {};
  node.style.transform = `translate(${keyValue(k.x, u, 0) * 100}%, ${keyValue(k.y, u, 0) * 100}%) scale(${keyValue(k.scale, u, 1)}) rotate(${keyValue(k.rotate, u, 0)}deg)`;
  return keyValue(k.opacity, u, 1);
}

function drawVideo(t, playing) {
  const tl = state.tl;
  const layout = tl ? videoLayout(tl) : [];
  const active = [];
  layout.forEach(([a, b], i) => { if (t >= a - 1e-4 && t < b - 1e-4) active.push(i); });
  if (!active.length && layout.length && t >= layout[layout.length - 1][0]) active.push(layout.length - 1);
  // Slot parity follows clip index, so the next clip preloads in the other element.
  const used = new Set();
  for (const i of active.slice(-2)) {
    const item = tl.tracks.video[i];
    const slot = slots[i % 2];
    used.add(slot);
    if (slot.dataset.file !== item.file) { slot.dataset.file = item.file; slot.src = url(item.file); }
    const u = clamp(t - layout[i][0], 0, itemDuration(item));
    let opacity = place(slot, item, u);
    const tr = item.transition;
    if (i && tr && tr.type !== 'cut' && u < tr.duration) opacity *= u / tr.duration;
    slot.style.opacity = String(opacity);
    slot.style.zIndex = String(i === active[active.length - 1] ? 2 : 1);
    slot.style.visibility = 'visible';
    slot.volume = clamp(item.volume ?? 1, 0, 1);
    slot.muted = muted || !!item.mute;
    sync(slot, sourceTime(item, u), playing, rateAt(item, u));
  }
  for (const slot of slots) {
    if (used.has(slot)) continue;
    slot.style.visibility = 'hidden';
    if (!slot.paused) slot.pause();
    const next = tl && active.length ? tl.tracks.video[active[active.length - 1] + 1] : null;
    if (next && slots[(active[active.length - 1] + 1) % 2] === slot && slot.dataset.file !== next.file) {
      slot.dataset.file = next.file;
      slot.src = url(next.file);
    }
  }
}

function pool(map, items, create, layer) {
  const ids = new Set(items.map((it) => it.id));
  for (const [id, node] of map) if (!ids.has(id)) { node.remove(); map.delete(id); }
  for (const it of items) {
    let node = map.get(it.id);
    if (node && node.dataset.file !== it.file) { node.remove(); node = null; }
    if (!node) {
      node = create(it);
      node.dataset.file = it.file;
      map.set(it.id, node);
      layer?.append(node);
    }
  }
}

function drawOverlaysAndAudio(t, playing) {
  const tl = state.tl;
  const broll = tl?.tracks.overlay || [];
  pool(overlays, broll, (it) => {
    const image = mediaInfo(it.file)?.kind === 'image' || /\.(png|jpe?g|webp)$/i.test(it.file);
    const node = el(image ? 'img' : 'video', { src: url(it.file), alt: '', playsinline: true, preload: 'auto' });
    node.muted = true;
    return node;
  }, $('overlayLayer'));
  for (const it of broll) {
    const node = overlays.get(it.id);
    const u = t - it.start;
    const visible = u >= 0 && u < it.out - it.in;
    node.className = `broll ${it.layout}`;
    node.style.visibility = visible ? 'visible' : 'hidden';
    if (!visible) { if (node.pause) node.pause(); continue; }
    node.style.opacity = String(place(node, { ...it, fit: it.layout === 'full' ? null : 'fill' }, u));
    if (node.tagName === 'VIDEO') {
      node.muted = muted || !(it.volume > 0);
      node.volume = clamp(it.volume || 0, 0, 1);
      sync(node, it.in + u, playing, 1);
    }
  }
  const music = tl?.tracks.audio || [];
  pool(audios, music, (it) => el('audio', { src: url(it.file), preload: 'auto' }), null);
  for (const it of music) {
    const node = audios.get(it.id);
    const u = t - it.start;
    if (u < 0 || u >= it.out - it.in) { node.pause(); continue; }
    node.muted = muted;
    node.volume = clamp(it.volume ?? 0.3, 0, 1);
    sync(node, it.in + u, playing, 1);
  }
}

function drawText(t) {
  const tl = state.tl;
  const texts = $('textLayer');
  const caps = $('captionLayer');
  const activeText = (tl?.tracks.text || []).filter((x) => t >= x.start && t < x.start + x.duration);
  const caption = (tl?.tracks.captions || []).find((x) => t >= x.start && t < x.end);
  const captionStyle = tl?.caption_style || state.caps?.presets?.styles?.[tl?.style]?.caption_preset || 'clean';
  const word = caption?.words?.findIndex((w) => t >= w.start && t < w.end) ?? -1;
  const key = JSON.stringify([tl?.version, tl?.style, activeText.map((x) => x.id), caption?.id, word, captionStyle]);
  if (texts.dataset.key === key) return;
  texts.dataset.key = key;
  const preset = state.caps?.presets?.styles?.[tl?.style];
  $('stage').style.setProperty('--style-accent', preset?.accent ? `#${preset.accent}` : '#30f0d1');
  texts.replaceChildren(...activeText.map((x) => el(`div.ttext.pos-${x.position}`, { dataset: { id: x.id, preset: x.preset } }, el('span', { text: x.text }))));
  if (!caption) { caps.replaceChildren(); return; }
  const inner = caption.words?.length
    ? caption.words.map((w, i) => el(`i${i === word ? '.now' : ''}`, { text: `${w.word.trim()} ` }))
    : [el('i', { text: caption.text })];
  caps.replaceChildren(el('div.ccap', { dataset: { preset: captionStyle, id: caption.id } }, el('span', {}, inner)));
}

export function draw() {
  const t = state.playhead;
  const has = !!state.tl && duration(state.tl) > 0;
  $('stageEmpty').hidden = has || mode === 'rendered';
  $('stageEmpty').querySelector('b').textContent = state.job ? 'No clips on the timeline yet' : 'Start with footage';
  $('stageEmpty').querySelector('span').textContent = state.job ? 'Clips appear here as they are added to this project.' : 'Drop your videos anywhere on this page, or use the Media tab. Then choose "Make my video".';
  if (mode === 'live') { // the proxy is hidden under a render: do not keep seeking it
    drawVideo(t, state.playing);
    drawOverlaysAndAudio(t, state.playing);
    drawText(t);
  }
  $('timecode').textContent = timecode(mode === 'rendered' ? $('renderedVideo').currentTime : t);
  $('durationLabel').textContent = timecode(duration(state.tl));
  updateTag();
}

function updateTag() {
  const tag = $('sourceTag');
  let text = state.tl ? 'LIVE PROXY · approximate' : state.job ? 'NO TIMELINE YET' : 'NO PROJECT';
  if (frameShown) text = 'RENDERED · accurate frame';
  else if (mode === 'rendered') text = `RENDERED · ${renderedName}`;
  if (tag.textContent !== text) tag.textContent = text;
  tag.dataset.kind = frameShown || mode === 'rendered' ? 'rendered' : 'live';
}

export function setPlaying(value) {
  if (mode === 'rendered') {
    const v = $('renderedVideo');
    if (value) v.play().catch(fail); else v.pause();
    return;
  }
  if (value && duration(state.tl) <= 0) return;
  if (value && state.playhead >= duration(state.tl) - 0.05) state.playhead = 0;
  state.playing = value;
  last = performance.now();
  hideFrame();
  syncPlayButton(value);
  if (value) requestAnimationFrame(tick); else draw();
}
function followRendered() {
  const video = $('renderedVideo');
  if (mode !== 'rendered' || renderedOffset === null || video.paused) return;
  seek(renderedOffset + video.currentTime, { follow: true });
  requestAnimationFrame(followRendered);
}
function syncPlayButton(playing) {
  $('playBtn').replaceChildren(icon(playing ? 'pause' : 'play'));
  emit('playing', playing);
}
function tick(now) {
  if (!state.playing) return;
  const total = duration(state.tl);
  let t = state.playhead + Math.min(0.1, (now - last) / 1000);
  last = now;
  if (t >= total) {
    if (loop) t = 0; else { seek(total, { follow: true }); setPlaying(false); return; }
  }
  seek(t, { follow: true });
  requestAnimationFrame(tick);
}
export const step = (frames) => {
  setPlaying(false);
  if (mode === 'rendered') { $('renderedVideo').currentTime += frames / 30; return; }
  seek(state.playhead + frames / (state.tl?.fps || 30), { follow: true, user: true });
};

export function setMode(next, name) {
  setPlaying(false);
  mode = next;
  const video = $('renderedVideo');
  if (name) {
    renderedName = name.label;
    renderedOffset = name.offset ?? null;
    if (video.dataset.src !== name.src) { video.dataset.src = name.src; video.src = name.src; }
  }
  video.pause();
  video.hidden = mode !== 'rendered';
  for (const id of ['proxyLayer', 'overlayLayer', 'textLayer', 'captionLayer']) $(id).hidden = mode === 'rendered';
  $('liveModeBtn').setAttribute('aria-checked', String(mode === 'live'));
  $('renderModeBtn').setAttribute('aria-checked', String(mode === 'rendered'));
  hideFrame();
  draw();
}

function hideFrame() {
  if (!frameShown) return;
  frameShown = false;
  $('frameImage').hidden = true;
  updateTag();
}

async function accurateFrame() {
  if (!state.job) return;
  setPlaying(false);
  const button = $('frameBtn');
  button.disabled = true;
  button.textContent = 'Rendering frame…';
  const t = state.playhead;
  try {
    const response = await fetch(`/api/frame/${state.job}?t=${t.toFixed(3)}&q=preview`);
    if (!response.ok) throw new Error((await response.json()).error);
    const blob = URL.createObjectURL(await response.blob());
    if (t === state.playhead) {
      const img = $('frameImage');
      if (img.src.startsWith('blob:')) URL.revokeObjectURL(img.src);
      img.src = blob;
      img.hidden = false;
      frameShown = true;
      updateTag();
    }
  } catch (error) { fail(error); }
  button.textContent = 'Accurate frame';
  button.disabled = !state.tl;
}

/** Flash the real reframe focus point on the stage. */
export function showReticle(x, y, color, ms) {
  const r = $('reticle');
  r.hidden = false;
  r.style.borderColor = color;
  r.animate([{ left: r.style.left || '50%', top: r.style.top || '50%', opacity: 0.2 }, { left: `${x * 100}%`, top: `${y * 100}%`, opacity: 1 }], { duration: ms, easing: 'cubic-bezier(.2,.8,.2,1)' });
  r.style.left = `${x * 100}%`;
  r.style.top = `${y * 100}%`;
  clearTimeout(r.timer);
  r.timer = setTimeout(() => { r.hidden = true; }, ms + 500);
}
export function typeOverlay(id, ms) {
  const node = document.querySelector(`#textLayer .ttext[data-id="${id}"] span`);
  if (!node) return;
  const text = node.textContent;
  const start = performance.now();
  const stepFn = (now) => {
    const p = Math.min(1, (now - start) / ms);
    node.textContent = text.slice(0, Math.ceil(text.length * p));
    if (p < 1 && node.isConnected) requestAnimationFrame(stepFn);
  };
  requestAnimationFrame(stepFn);
}

export function init() {
  for (let i = 0; i < 2; i += 1) {
    const video = el('video', { playsinline: true, preload: 'auto' });
    video.addEventListener('loadedmetadata', () => draw());
    video.addEventListener('seeked', () => { if (!state.playing) draw(); });
    slots.push(video);
    $('proxyLayer').append(video);
  }
  new ResizeObserver(sizeStage).observe($('stageWrap'));
  $('toStartBtn').append(icon('start'));
  $('stepBackBtn').append(icon('back'));
  $('stepFwdBtn').append(icon('fwd'));
  $('playBtn').append(icon('play'));
  $('loopBtn').append(icon('loop'));
  $('muteBtn').append(icon('sound'));
  $('playBtn').addEventListener('click', () => setPlaying(mode === 'rendered' ? $('renderedVideo').paused : !state.playing));
  $('stepBackBtn').addEventListener('click', () => step(-1));
  $('stepFwdBtn').addEventListener('click', () => step(1));
  $('toStartBtn').addEventListener('click', () => { if (mode === 'rendered') $('renderedVideo').currentTime = 0; else seek(0, { follow: true, user: true }); });
  $('loopBtn').addEventListener('click', () => { loop = !loop; $('renderedVideo').loop = loop; $('loopBtn').setAttribute('aria-pressed', String(loop)); });
  $('muteBtn').addEventListener('click', () => {
    muted = !muted;
    $('renderedVideo').muted = muted;
    $('muteBtn').replaceChildren(icon(muted ? 'muted' : 'sound'));
    $('muteBtn').setAttribute('aria-pressed', String(muted));
    draw();
  });
  $('guidesBtn').addEventListener('click', () => {
    const show = $('guides').hidden;
    $('guides').hidden = !show;
    $('guidesBtn').setAttribute('aria-pressed', String(show));
  });
  $('frameBtn').addEventListener('click', accurateFrame);
  $('liveModeBtn').addEventListener('click', () => setMode('live'));
  $('renderModeBtn').addEventListener('click', () => setMode('rendered'));
  for (const name of ['play', 'pause']) $('renderedVideo').addEventListener(name, () => syncPlayButton(name === 'play'));
  $('renderedVideo').addEventListener('timeupdate', () => { $('timecode').textContent = timecode($('renderedVideo').currentTime); });
  $('renderedVideo').addEventListener('play', followRendered);
  on('timeline', () => { $('frameBtn').disabled = !state.tl; hideFrame(); sizeStage(); $('textLayer').dataset.key = ''; draw(); });
  on('playhead', (meta) => { if (meta.user) { hideFrame(); if (mode === 'rendered') { $('renderedVideo').currentTime = Math.max(0, state.playhead - (renderedOffset || 0)); } } draw(); });
  on('media', draw);
  on('selection', () => { const f = find(state.tl, state.selection); if (!f) $('reticle').hidden = true; });
  sizeStage();
}
