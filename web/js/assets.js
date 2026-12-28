/* Measured media assets: waveform peaks and thumbnail sprites, fetched once per file. */
import { api } from './util.js';

const TILES = 16;
const waves = new Map();
const sprites = new Map();
export const thumbUrl = (name, n = TILES) => `/api/media/${encodeURIComponent(name)}/thumbs?n=${n}`;

export function waveform(name, redraw) {
  if (!waves.has(name)) {
    waves.set(name, { peaks: null, rate: 4 });
    api(`/api/media/${encodeURIComponent(name)}/waveform`)
      .then((data) => { waves.set(name, data); redraw(); })
      .catch(() => waves.set(name, { peaks: [], rate: 4 }));
  }
  return waves.get(name);
}

export function sprite(name, kind, redraw) {
  if (!sprites.has(name)) {
    const img = new Image();
    img.onload = () => redraw();
    img.src = thumbUrl(name, kind === 'image' ? 1 : TILES);
    sprites.set(name, { img, tiles: kind === 'image' ? 1 : TILES });
  }
  const s = sprites.get(name);
  return s.img.complete && s.img.naturalWidth ? s : null;
}

export function sizeCanvas(canvas, width, height) {
  const ratio = Math.min(2, window.devicePixelRatio || 1);
  const w = Math.max(1, Math.min(8000, Math.round(width * ratio)));
  const h = Math.max(1, Math.round(height * ratio));
  canvas.width = w;
  canvas.height = h;
  const ctx = canvas.getContext('2d');
  ctx.setTransform(w / Math.max(1, width), 0, 0, h / Math.max(1, height), 0, 0);
  return ctx;
}

export function drawFilmstrip(ctx, s, width, height, from, to, total) {
  const tw = s.img.naturalWidth / s.tiles;
  const th = s.img.naturalHeight;
  const cell = Math.max(24, height * (tw / th));
  for (let x = 0; x < width; x += cell) {
    const t = from + ((x + cell / 2) / width) * (to - from);
    const i = s.tiles === 1 ? 0 : Math.max(0, Math.min(s.tiles - 1, Math.floor((t / total) * s.tiles)));
    ctx.drawImage(s.img, i * tw, 0, tw, th, x, 0, cell, height);
  }
}

/** Mirrored bars for peaks[from..to] seconds. */
export function drawWave(ctx, peaks, rate, width, height, from, to, color) {
  ctx.fillStyle = color;
  const bar = 3;
  for (let x = 0; x < width; x += bar) {
    const a = Math.floor((from + (x / width) * (to - from)) * rate);
    const b = Math.max(a + 1, Math.ceil((from + ((x + bar) / width) * (to - from)) * rate));
    let peak = 0;
    for (let i = a; i < b && i < peaks.length; i += 1) peak = Math.max(peak, peaks[i] || 0);
    const h = Math.max(1, peak * (height - 2));
    ctx.fillRect(x, (height - h) / 2, bar - 1, h);
  }
}
