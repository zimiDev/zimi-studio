/* Client mirror of the timeline maths in studio/timeline.py (display only; the server stays authoritative). */
import { round, clamp } from './util.js';

export const emptyTracks = () => ({ video: [], overlay: [], text: [], captions: [], audio: [] });
export const speedOf = (it) => (it.ramp ? (it.ramp.from + it.ramp.to) / 2 : it.speed || 1);
export const itemDuration = (it) => it.freeze || round((it.out - it.in) / speedOf(it));

export function videoLayout(tl) {
  let t = 0;
  return tl.tracks.video.map((it, i) => {
    const d = itemDuration(it);
    const tr = it.transition || { type: 'cut', duration: 0 };
    const start = Math.max(0, t - (i && tr.type !== 'cut' ? tr.duration : 0));
    t = start + d;
    return [round(start), round(start + d)];
  });
}

/** Absolute [start, end] for any item on any track. */
export function span(tl, track, index) {
  const it = tl.tracks[track][index];
  if (track === 'video') return videoLayout(tl)[index];
  if (track === 'text') return [it.start, it.start + it.duration];
  if (track === 'captions') return [it.start, it.end];
  return [it.start, it.start + (it.out - it.in)];
}

export function duration(tl) {
  if (!tl) return 0;
  const ends = videoLayout(tl).map((x) => x[1]);
  for (const track of ['overlay', 'audio']) for (const it of tl.tracks[track]) ends.push(it.start + it.out - it.in);
  for (const it of tl.tracks.text) ends.push(it.start + it.duration);
  for (const it of tl.tracks.captions) ends.push(it.end);
  return round(Math.max(0, ...ends));
}

export function find(tl, id) {
  if (!tl || !id) return null;
  for (const [track, items] of Object.entries(tl.tracks)) {
    const index = items.findIndex((it) => it.id === id);
    if (index >= 0) return { track, index, item: items[index] };
  }
  return null;
}

/** Source time shown at clip-local timeline time u (speed or linear ramp). */
export function sourceTime(it, u) {
  if (it.freeze) return it.in;
  if (!it.ramp) return it.in + u * (it.speed || 1);
  const d = itemDuration(it) || 1;
  return it.in + it.ramp.from * u + ((it.ramp.to - it.ramp.from) * u * u) / (2 * d);
}
export const rateAt = (it, u) => (it.ramp
  ? clamp(it.ramp.from + (it.ramp.to - it.ramp.from) * (u / (itemDuration(it) || 1)), 0.25, 4)
  : it.speed || 1);

const EASE = {
  linear: (p) => p,
  'ease-in': (p) => p * p,
  'ease-out': (p) => 1 - (1 - p) * (1 - p),
  'ease-in-out': (p) => (p < 0.5 ? 2 * p * p : 1 - 2 * (1 - p) * (1 - p)),
  hold: () => 0,
};
export function keyValue(keys, t, fallback) {
  if (!keys || !keys.length) return fallback;
  if (t <= keys[0].t) return keys[0].v;
  for (let i = 1; i < keys.length; i += 1) {
    if (t <= keys[i].t) {
      const a = keys[i - 1];
      const b = keys[i];
      return a.v + (b.v - a.v) * (EASE[a.ease] || EASE.linear)((t - a.t) / (b.t - a.t));
    }
  }
  return keys[keys.length - 1].v;
}

/**
 * Re-create the state after one server-confirmed op, from its sanitized payload.
 * Returns null when the payload alone is not enough (captions, undo, redo): the caller fetches.
 */
export function applyOp(tl, op) {
  const next = structuredClone(tl);
  const found = op.id ? find(next, op.id) : null;
  const t = next.tracks;
  switch (op.op) {
    case 'add_clip':
      if (find(next, op.id)) return next;
      t.video.splice(op.index ?? t.video.length, 0, { id: op.id, file: op.file, in: op.in, out: op.out, speed: 1, ramp: null, fit: null, reframe: { mode: 'center', x: 0.5, y: 0.5 }, effect: 'none', keyframes: {}, transition: { type: 'cut', duration: 0 }, volume: 1, mute: false });
      return next;
    case 'add_overlay':
      if (!found) t.overlay.push({ id: op.id, file: op.file, in: op.in, out: op.out, start: op.start, layout: op.layout, keyframes: {}, volume: 0 });
      return next;
    case 'add_audio':
      if (!found) t.audio.push({ id: op.id, file: op.file, in: op.in, out: op.out, start: op.start, volume: op.volume, role: op.role });
      return next;
    case 'add_text':
      if (!found) t.text.push({ id: op.id, text: op.text, start: op.start, duration: op.duration, preset: op.preset, position: op.position });
      return next;
    case 'set_project':
      for (const k of ['style', 'format', 'language', 'caption_style', 'brand']) if (k in op) next[k] = op[k];
      for (const k of ['target_lufs', 'denoise', 'duck', 'voice']) if (k in op) next.audio_master[k] = op[k];
      return next;
    case 'set_meta':
      for (const [k, v] of Object.entries(op)) if (k !== 'op' && k !== 'trend' && k !== 'post_caption') next.meta[k] = v;
      return next;
    case 'set_captions': case 'undo': case 'redo': case 'create':
      return null;
    default: break;
  }
  if (!found) return null;
  const { track, index, item } = found;
  switch (op.op) {
    case 'trim_clip': item.in = op.in; item.out = op.out; break;
    case 'move_clip':
      if (track === 'video') { t.video.splice(index, 1); t.video.splice(op.index, 0, item); }
      else if (track === 'captions') { item.end = round(op.start + item.end - item.start); item.start = op.start; item.words = []; }
      else item.start = op.start;
      break;
    case 'split_clip': {
      const cut = round(item.in + op.at * (item.ramp ? 1 : item.speed || 1));
      const second = { ...structuredClone(item), id: op.new_id, in: cut, ramp: null, transition: { type: 'cut', duration: 0 }, keyframes: {} };
      item.out = cut; item.ramp = null;
      t.video.splice(index + 1, 0, second);
      break;
    }
    case 'delete_item': t[track].splice(index, 1); break;
    case 'set_speed':
      if ('from' in op) { item.ramp = { from: op.from, to: op.to }; item.speed = 1; } else { item.speed = op.speed; item.ramp = null; }
      if ('smooth' in op) item.smooth = op.smooth;
      break;
    case 'freeze_frame':
      if (op.new_id) return null;            // splits the clip: fetch the result
      item.freeze = op.duration;
      break;
    case 'set_stabilize': item.stabilize = op.strength; break;
    case 'set_audio_offset': item.lead = op.lead; item.tail = op.tail; break;
    case 'set_chroma_key':
      if (op.color) item.key = { color: op.color, similarity: op.similarity, blend: op.blend }; else delete item.key;
      break;
    case 'set_transition': item.transition = { type: op.type, duration: op.duration }; break;
    case 'set_effect': item.effect = op.effect; break;
    case 'set_keyframes':
      item.keyframes = { ...item.keyframes };
      if (op.keys.length) item.keyframes[op.prop] = op.keys; else delete item.keyframes[op.prop];
      break;
    case 'set_reframe': item.reframe = { mode: op.mode, x: op.x, y: op.y }; if (op.fit) item.fit = op.fit; break;
    case 'set_audio': if (op.volume !== null) item.volume = op.volume; item.mute = op.mute; break;
    case 'edit_text':
      for (const [k, v] of Object.entries(op)) if (k !== 'op' && k !== 'id') { if (k === 'text' && track === 'captions' && v !== item.text) item.words = []; item[k] = v; }
      break;
    default: return null;
  }
  return next;
}
