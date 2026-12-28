/* Live events: Server-Sent Events with Last-Event-ID resume, polling as the fallback. */
import { api } from './util.js';

let source = null;
let timer = 0;
let job = '';
let offset = 0;
let handler = null;
let session = 0;

export function disconnect() {
  session += 1;
  source?.close();
  source = null;
  clearTimeout(timer);
  job = '';
}

export function connect(nextJob, startOffset, onEvent) {
  disconnect();
  job = nextJob;
  offset = startOffset;
  handler = onEvent;
  open(session);
}

/** Poll now (after an operator action) instead of waiting for the idle timer. */
export function wake() {
  if (job && !source) { clearTimeout(timer); poll(session, 4000); }
}

function open(token) {
  if (token !== session) return;
  if (!window.EventSource) { poll(token, 1200); return; }
  const es = new EventSource(`/api/stream/${job}?offset=${offset}`);
  source = es;
  es.onmessage = (event) => {
    if (token !== session) return;
    offset = Number(event.lastEventId) || offset + 1;
    handler(JSON.parse(event.data));
  };
  es.addEventListener('end', () => { es.close(); source = null; idle(token, 4000); });
  es.onerror = () => {
    // While CONNECTING the browser retries by itself and sends Last-Event-ID.
    if (es.readyState === EventSource.CLOSED) { source = null; poll(token, 1500); }
  };
}

function idle(token, ms) {
  if (token === session) timer = setTimeout(() => poll(token, ms), ms);
}

async function poll(token, ms) {
  if (token !== session) return;
  try {
    const data = await api(`/api/events/${job}?offset=${offset}`);
    if (token !== session) return;
    offset = data.offset;
    data.events.forEach(handler);
    if (data.events.length && window.EventSource) { open(token); return; }
  } catch { /* server restarting: keep trying */ }
  idle(token, ms);
}
