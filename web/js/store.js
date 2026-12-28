/* Shared client state. The timeline shown is always one the server has confirmed. */
import { api, post, fail, toast, clamp } from './util.js';
import { duration } from './model.js';

export const state = {
  caps: null, styles: [], media: [], mediaByName: new Map(), picked: new Set(),
  job: '', detail: null, tl: null, selection: null, playhead: 0, playing: false,
  replaying: false, renderedWaves: new Map(),
};

const listeners = new Map();
export function on(name, fn) { (listeners.get(name) || listeners.set(name, []).get(name)).push(fn); }
export function emit(name, data) { for (const fn of listeners.get(name) || []) fn(data); }

export function setTimeline(tl, meta = {}) {
  const previous = state.tl;
  state.tl = tl;
  if (state.selection && (!tl || !Object.values(tl.tracks).some((items) => items.some((it) => it.id === state.selection)))) state.selection = null;
  state.playhead = clamp(state.playhead, 0, duration(tl));
  emit('timeline', { previous, tl, ...meta });
}
export function select(id, meta = {}) {
  if (state.selection === id) return;
  state.selection = id;
  emit('selection', meta);
}
export function seek(t, meta = {}) {
  state.playhead = clamp(t, 0, duration(state.tl));
  emit('playhead', meta);
}

export const mediaInfo = (name) => state.mediaByName.get(name);
export async function refreshMedia() {
  state.media = await api('/api/media');
  state.mediaByName = new Map(state.media.map((m) => [m.name, m]));
  for (const name of [...state.picked]) if (!state.mediaByName.has(name)) state.picked.delete(name);
  emit('media');
}

/** Why the operator cannot edit right now, or '' when editing is allowed. */
export function lockReason() {
  if (state.replaying) return 'Replay in progress';
  if (state.detail?.running && state.detail.mode !== 'render') return 'A run is editing this project';
  return '';
}

let chain = Promise.resolve();
/** Send one operator edit; the returned timeline is applied as-is (no optimistic updates). */
export function sendOp(op) {
  const run = async () => {
    if (!state.job) throw new Error('Open a project first');
    const locked = lockReason();
    if (locked) throw new Error(`${locked}. Editing is paused.`);
    const job = state.job;
    const result = await post(`/api/op/${job}`, op);
    if (job === state.job) {
      emit('userop', result.event);
      setTimeline(result.timeline, { event: result.event });
    }
    return result;
  };
  const next = chain.then(run, run).catch((error) => { fail(error); emit('oprejected', op); return null; });
  chain = next;
  return next;
}
export { toast };
