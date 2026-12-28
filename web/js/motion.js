/* Motion tab: text lines to motion graphics. Posts to /api/motion and hands the job to the app. */
import { $, el, post } from './util.js';
import { state, on } from './store.js';

const MAX_LINES = 14;
const MAX_CHARS = 90;
let format = '9:16';
let sending = false;
let opened = async () => {};

const lines = () => $('motionLines').value.split('\n').map((s) => s.trim()).filter(Boolean);
const images = () => state.media.filter((m) => m.kind === 'image' && state.picked.has(m.name)).map((m) => m.name);

/** '' when the text fits the limits, otherwise what to fix. */
function problem(list) {
  if (!list.length) return 'Write at least one line.';
  if (list.length > MAX_LINES) return `Too many lines: ${list.length}. The limit is ${MAX_LINES}.`;
  const long = list.findIndex((s) => [...s].length > MAX_CHARS);
  return long < 0 ? '' : `Line ${long + 1} is longer than ${MAX_CHARS} characters.`;
}

function refresh() {
  const n = lines().length;
  $('motionCount').textContent = `${n} / ${MAX_LINES} scenes · up to ${MAX_CHARS} characters each`;
  $('motionBeatOut').textContent = `${Number($('motionBeat').value).toFixed(1)} s`;
  $('motionBtn').disabled = sending || !state.caps?.render;
}

function media() {
  const chosen = images();
  $('motionImages').textContent = chosen.length ? `Images: ${chosen.join(', ')}` : 'Images (optional): tick them in the Media tab.';
  const select = $('motionMusic');
  const current = select.value;
  const audio = state.media.filter((m) => m.kind === 'audio');
  select.replaceChildren(el('option', { value: '', text: audio.length ? 'No music' : 'No audio files in the bin' }),
    ...audio.map((m) => el('option', { value: m.name, text: m.name, selected: m.name === current })));
}

async function submit(event) {
  event.preventDefault();
  if (sending) return;
  const list = lines();
  $('motionError').textContent = problem(list);
  if ($('motionError').textContent) return;
  sending = true;
  refresh();
  try {
    const result = await post('/api/motion', {
      lines: list, cta: $('motionCta').value.trim(), language: $('motionLanguage').value, format,
      palette: $('motionPalette').value, beat: Number($('motionBeat').value), images: images(),
      music: $('motionMusic').value || null, sound: $('motionSound').value, quality: $('motionQuality').value,
    });
    await opened(result.job);
  } catch (error) { $('motionError').textContent = error.message; }
  sending = false;
  refresh();
}

export function init(onJob) {
  opened = onJob;
  $('motionFormat').replaceChildren(...Object.keys(state.caps.formats).map((f) => el('button', { type: 'button', role: 'radio', 'aria-checked': String(f === format), text: f, onclick: (e) => {
    format = f;
    for (const b of $('motionFormat').children) b.setAttribute('aria-checked', String(b === e.currentTarget));
  } })));
  $('motionForm').addEventListener('input', refresh);
  $('motionForm').addEventListener('submit', submit);
  on('media', media);
  on('picked', media);
  media();
  refresh();
}
