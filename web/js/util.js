export const $ = (id) => document.getElementById(id);
export const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
export const round = (v, n = 3) => Math.round(v * 10 ** n) / 10 ** n;
export const reducedMotion = () => matchMedia('(prefers-reduced-motion: reduce)').matches;

/** el('div.cls', {attr, onclick, dataset, style}, ...children). Text children are never parsed as HTML. */
export function el(spec, props = {}, ...children) {
  const [tag, ...cls] = spec.split('.');
  const node = document.createElement(tag || 'div');
  if (cls.length) node.className = cls.join(' ');
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue;
    if (k === 'dataset') Object.assign(node.dataset, v);
    else if (k === 'style') Object.assign(node.style, v);
    else if (k.startsWith('on')) node.addEventListener(k.slice(2), v);
    else if (k === 'text') node.textContent = v;
    else if (k in node && typeof v !== 'string') node[k] = v;
    else node.setAttribute(k, v === true ? '' : v);
  }
  node.append(...children.flat().filter((c) => c !== null && c !== undefined && c !== false));
  return node;
}

export function timecode(s, fps = 30) {
  const f = Math.max(0, Math.round(s * fps));
  const p = (n) => String(n).padStart(2, '0');
  return `${p(Math.floor(f / fps / 60))}:${p(Math.floor(f / fps) % 60)}:${p(f % fps)}`;
}
export const seconds = (s) => (s === null || s === undefined ? '' : `${s.toFixed(s < 10 ? 2 : 1)}s`);

export class HttpError extends Error {
  constructor(message, status) { super(message); this.status = status; }
}
export async function api(path, options) {
  const response = await fetch(path, options);
  let body = {};
  try { body = await response.json(); } catch { /* non-JSON error */ }
  if (!response.ok) throw new HttpError(body.error || `Request failed (${response.status})`, response.status);
  if (response.status === 202 && body.status === 'running') body.pending = true;
  return body;
}
export const post = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

let toastTimer = 0;
export function toast(message, kind = 'info') {
  const node = $('toast');
  node.textContent = message;
  node.dataset.kind = kind;
  node.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { node.hidden = true; }, kind === 'error' ? 6000 : 3200);
}
export const fail = (error) => toast(error.message || String(error), 'error');

/* Original 16px line icons. */
const PATHS = {
  undo: 'M6 4 2.5 7.5 6 11M3 7.5h7a3.5 3.5 0 0 1 0 7H8',
  redo: 'M10 4l3.5 3.5L10 11M13 7.5H6a3.5 3.5 0 0 0 0 7h2',
  play: 'M5 3.5v9l7.5-4.5z',
  pause: 'M5.5 3.5v9M10.5 3.5v9',
  back: 'M10 4 6 8l4 4M4.5 4v8',
  fwd: 'M6 4l4 4-4 4M11.5 4v8',
  start: 'M11.5 4 7.5 8l4 4M8 4 4 8l4 4',
  loop: 'M4 6.5A3 3 0 0 1 6.5 5H12m-2-2 2 2-2 2M12 9.5a3 3 0 0 1-2.500 1.500H4m2 2-2-2 2-2',
  sound: 'M2.500 6v4h2.500l3.500 3V3L5 6zM11 5.500a3.500 3.500 0 0 1 0 5M13 3.500a6 6 0 0 1 0 9',
  muted: 'M2.500 6v4h2.500l3.500 3V3L5 6zM11 6l3.500 4M14.500 6 11 10',
  panel: 'M2.500 3h11v10h-11zM10 3v10',
  plus: 'M8 3v10M3 8h10',
};
export function icon(name) {
  const span = document.createElement('span');
  span.className = 'ico';
  span.innerHTML = `<svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${PATHS[name]}"/></svg>`;
  return span;
}
