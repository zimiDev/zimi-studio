#!/usr/bin/env python3
"""Real-browser end-to-end test: Google Chrome (headless) driven over the DevTools protocol.

    python3 tests/browser_e2e.py [--shots DIR] [--chrome /usr/bin/google-chrome]

Runs a server on a temporary copy of the project with synthetic clips. Agent events used for the
cursor screenshots are TEST FIXTURES written into that temporary copy only; they are not product
data and do not represent a real Claude run.
"""
import argparse
import base64
import hashlib
import json
import os
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import textwrap
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class CDP:
    """Just enough of RFC 6455 and the DevTools protocol."""

    def __init__(self, url):
        host, _, path = url[len('ws://'):].partition('/')
        name, port = host.split(':')
        self.sock = socket.create_connection((name, int(port)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((f'GET /{path} HTTP/1.1\r\nHost: {host}\r\nUpgrade: websocket\r\nConnection: Upgrade\r\n'
                           f'Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n').encode())
        self.buffer = b''
        while b'\r\n\r\n' not in self.buffer:
            self.buffer += self.sock.recv(4096)
        head, self.buffer = self.buffer.split(b'\r\n\r\n', 1)
        accept = base64.b64encode(hashlib.sha1((key + '258EAFA5-E914-47DA-95CA-C5AB0DC85B11').encode()).digest())
        if b'101' not in head.split(b'\r\n')[0] or accept not in head:
            raise RuntimeError('websocket handshake failed')
        self.ids = 0
        self.errors = []

    def _read(self, n):
        while len(self.buffer) < n:
            chunk = self.sock.recv(65536)
            if not chunk:
                raise ConnectionError('browser closed the connection')
            self.buffer += chunk
        data, self.buffer = self.buffer[:n], self.buffer[n:]
        return data

    def _frame(self, opcode, payload):
        n = len(payload)
        head = bytes([0x80 | opcode])
        head += bytes([0x80 | n]) if n < 126 else bytes([0x80 | 126]) + struct.pack('>H', n) if n < 65536 else bytes([0x80 | 127]) + struct.pack('>Q', n)
        mask = os.urandom(4)
        self.sock.sendall(head + mask + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def _message(self):
        data = b''
        while True:
            b0, b1 = self._read(2)
            n = b1 & 127
            if n == 126:
                n = struct.unpack('>H', self._read(2))[0]
            elif n == 127:
                n = struct.unpack('>Q', self._read(8))[0]
            payload = self._read(n)
            opcode = b0 & 15
            if opcode == 9:
                self._frame(10, payload)
                continue
            if opcode == 8:
                raise ConnectionError('websocket closed')
            data += payload
            if b0 & 0x80:
                return json.loads(data)

    def _event(self, message):
        method, p = message.get('method'), message.get('params', {})
        if method == 'Runtime.exceptionThrown':
            d = p['exceptionDetails']
            self.errors.append('exception: ' + (d.get('exception', {}).get('description') or d.get('text', '')))
        elif method == 'Runtime.consoleAPICalled' and p.get('type') in ('error', 'assert'):
            self.errors.append('console: ' + ' '.join(str(a.get('value', a.get('description'))) for a in p['args']))
        elif method == 'Log.entryAdded' and p['entry'].get('level') == 'error':
            self.errors.append(f"log: {p['entry'].get('text')} {p['entry'].get('url', '')}")

    def call(self, method, **params):
        self.ids += 1
        self._frame(1, json.dumps({'id': self.ids, 'method': method, 'params': params}).encode())
        while True:
            message = self._message()
            if message.get('id') == self.ids:
                if 'error' in message:
                    raise RuntimeError(f'{method}: {message["error"]}')
                return message.get('result', {})
            self._event(message)

    # -- page helpers ------------------------------------------------------

    def js(self, expression):
        result = self.call('Runtime.evaluate', expression=expression, returnByValue=True, awaitPromise=True)
        if 'exceptionDetails' in result:
            raise RuntimeError(f'{expression}: {result["exceptionDetails"]["exception"].get("description")}')
        return result['result'].get('value')

    def wait(self, expression, timeout=20, label=None):
        end = time.time() + timeout
        while time.time() < end:
            if self.js(expression):
                return
            time.sleep(0.1)
        raise AssertionError(f'timed out waiting for {label or expression}')

    def rect(self, selector):
        r = self.js(f'(() => {{ const n = document.querySelector({json.dumps(selector)}); if (!n) return null;'
                    ' n.scrollIntoView({block: "nearest", inline: "nearest"}); const r = n.getBoundingClientRect();'
                    ' return {x: r.x, y: r.y, w: r.width, h: r.height}; })()')
        assert r and r['w'] > 0, f'not visible: {selector}'
        return r

    def mouse(self, kind, x, y, **extra):
        self.call('Input.dispatchMouseEvent', type=kind, x=x, y=y, **extra)

    def click(self, selector, fx=0.5, fy=0.5):
        r = self.rect(selector)
        x, y = r['x'] + r['w'] * fx, r['y'] + r['h'] * fy
        self.mouse('mouseMoved', x, y)
        self.mouse('mousePressed', x, y, button='left', clickCount=1)
        self.mouse('mouseReleased', x, y, button='left', clickCount=1)

    def drag(self, selector, dx, dy=0):
        r = self.rect(selector)
        x, y = r['x'] + r['w'] / 2, r['y'] + r['h'] / 2
        self.mouse('mouseMoved', x, y)
        self.mouse('mousePressed', x, y, button='left', clickCount=1)
        for i in range(1, 9):
            self.mouse('mouseMoved', x + dx * i / 8, y + dy * i / 8, button='left', buttons=1)
        self.mouse('mouseReleased', x + dx, y + dy, button='left', clickCount=1)

    def touch_drag(self, selector, dx):
        r = self.rect(selector)
        x, y = r['x'] + r['w'] / 2, r['y'] + r['h'] / 2
        self.call('Input.dispatchTouchEvent', type='touchStart', touchPoints=[{'x': x, 'y': y}])
        for i in range(1, 9):
            self.call('Input.dispatchTouchEvent', type='touchMove', touchPoints=[{'x': x + dx * i / 8, 'y': y}])
        self.call('Input.dispatchTouchEvent', type='touchEnd', touchPoints=[])

    def key(self, key, code, vk, modifiers=0):
        common = {'key': key, 'code': code, 'windowsVirtualKeyCode': vk, 'modifiers': modifiers}
        self.call('Input.dispatchKeyEvent', type='rawKeyDown', **common)
        self.call('Input.dispatchKeyEvent', type='keyUp', **common)

    def shot(self, path):
        data = self.call('Page.captureScreenshot', format='png')['data']
        path.write_bytes(base64.b64decode(data))
        print('  screenshot', path)

    def viewport(self, w, h, mobile=False):
        self.call('Emulation.setDeviceMetricsOverride', width=w, height=h, deviceScaleFactor=1, mobile=mobile)
        self.call('Emulation.setTouchEmulationEnabled', enabled=mobile)


FIXTURE = textwrap.dedent('''
    # TEST FIXTURE: writes agent-attributed events into a temporary project copy.
    import sys, time
    from studio import engine as e, timeline as T
    job = sys.argv[1]
    def life(agent, action, **extra):
        e.append_event(job, {'time': time.time(), 'origin': 'claude', 'agent': agent, 'agent_id': 'fx-' + agent,
                             'action': action, 'message': '', **extra})
    def op(agent, body):
        T.apply_op(job, body, {'origin': 'claude', 'agent': agent, 'agent_id': 'fx-' + agent})
    video = T.load(job)['tracks']['video']
    first, second = video[0]['id'], video[1]['id']
    for name in ('editor', 'motion', 'captions'):
        life(name, 'agent.started', agent_type=name)
    life('editor', 'tool.started', tool='mcp__zimi__trim_clip')
    op('editor', {'op': 'trim_clip', 'id': first, 'in': 0.3, 'out': video[0]['out']})
    time.sleep(0.9)
    op('motion', {'op': 'set_transition', 'id': second, 'type': 'fade', 'duration': 0.5})
    op('motion', {'op': 'set_keyframes', 'id': first, 'prop': 'scale', 'keys': [{'t': 0.2, 'v': 1}, {'t': 1.4, 'v': 1.2}]})
    op('captions', {'op': 'set_captions', 'items': [{'start': i * 0.9, 'end': i * 0.9 + 0.85, 'text': t} for i, t in
                    enumerate(['Fixture caption one', 'Fixture caption two', 'Fixture caption three'])]})
    op('motion', {'op': 'add_text', 'text': 'Fixture headline', 'start': 0.2, 'duration': 2.2, 'preset': 'title', 'position': 'top'})
    time.sleep(1.2)
    op('editor', {'op': 'split_clip', 'id': second, 'at': 1.2})
    time.sleep(1.5)
    op('editor', {'op': 'set_effect', 'id': first, 'effect': 'zoom-in'})
    time.sleep(0.6)
    for name in ('editor', 'motion', 'captions'):
        life(name, 'agent.finished', agent_type=name)
''')


def free_port():
    with socket.socket() as s:
        s.bind(('127.0.0.1', 0))
        return s.getsockname()[1]


def make_clips(folder):
    specs = [('harbor.mp4', 'gradients=size=540x960:rate=30:c0=0x1d3557:c1=0xe76f51:speed=0.03:duration=6', 220),
             ('workshop.mp4', 'gradients=size=540x960:rate=30:c0=0x264653:c1=0xe9c46a:speed=0.05:duration=6', 330)]
    for name, video, hz in specs:
        subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', video, '-f', 'lavfi', '-i',
                        f"aevalsrc='0.6*sin(2*PI*{hz}*t)*abs(sin(2.3*t))*lt(mod(t,2.6),2.1)':s=48000:d=6",
                        '-filter_complex', "[0:v]drawbox=x=170:y=380:w=200:h=200:color=white@0.25:t=fill[bg];color=black@0.35:s=120x120:r=30:d=6,format=yuva420p[box];[bg][box]overlay=x=60:y='120+40*t'[v]",
                        '-map', '[v]', '-map', '1:a',
                        '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', str(folder / name)], check=True)
    return [folder / s[0] for s in specs]


NO_OVERFLOW = 'document.documentElement.scrollWidth <= innerWidth && document.body.scrollWidth <= innerWidth'
COUNT = 'document.querySelectorAll(".lane.l-video .item").length'


def run(cdp, base, studio, clips, shots):
    def api(path, data=None, ctype='application/json'):
        req = urllib.request.Request(base + path, data=data, headers={'Content-Type': ctype} if data else {})
        with urllib.request.urlopen(req, timeout=60) as r:
            return json.load(r)

    def timeline(job):
        return api(f'/api/timeline/{job}')

    for domain in ('Page', 'Runtime', 'Log', 'DOM'):
        cdp.call(f'{domain}.enable')

    print('desktop 1440x900')
    cdp.viewport(1440, 900)
    cdp.call('Page.navigate', url=base + '/')
    cdp.wait('document.body?.dataset.ready === "true"', label='app ready')
    time.sleep(0.4)
    assert cdp.js(NO_OVERFLOW)
    cdp.shot(shots / 'desktop-1-empty.png')

    # Real drag and drop: a file dropped on the preview, away from the drop box. Then the file picker.
    assert cdp.js('document.querySelector("#makeBtn").disabled')
    blob = base64.b64encode(clips[0].read_bytes()).decode()
    cdp.js('(() => { const raw = atob("' + blob + '"); const bytes = Uint8Array.from(raw, (c) => c.charCodeAt(0)); const dt = new DataTransfer();'
           f'dt.items.add(new File([bytes], "{clips[0].name}", {{ type: "video/mp4" }}));'
           'window.testDrop = dt; const stage = document.querySelector("#stage");'
           'stage.dispatchEvent(new DragEvent("dragover", { dataTransfer: dt, bubbles: true, cancelable: true })); })()')
    assert cdp.js('document.body.classList.contains("dropping")'), 'no drop hint'
    cdp.js('document.querySelector("#stage").dispatchEvent(new DragEvent("drop", { dataTransfer: window.testDrop, bubbles: true, cancelable: true }))')
    cdp.wait('document.querySelectorAll(".media").length === 1 && !document.body.classList.contains("dropping")', label='dropped file')
    root = cdp.call('DOM.getDocument')['root']['nodeId']
    node = cdp.call('DOM.querySelector', nodeId=root, selector='#uploadInput')['nodeId']
    cdp.call('DOM.setFileInputFiles', files=[str(clips[1])], nodeId=node)
    cdp.wait('document.querySelectorAll(".media").length === 2 && document.querySelectorAll(".pick input:checked").length === 2', label='picked file')
    assert cdp.js('!document.querySelector("#makeBtn").disabled')
    cdp.shot(shots / 'desktop-1b-footage-added.png')
    print('  drag and drop, file picker ok')
    cdp.click('#newProjectBtn')
    cdp.wait(f'{COUNT} === 2', label='two clips on V1')
    job = cdp.js('location.hash.slice(1)')
    assert len(job) == 12, job
    time.sleep(1.2)

    # Trim by dragging the right handle: the server timeline and the DOM must both change.
    clips_v1 = timeline(job)['tracks']['video']
    first = clips_v1[0]['id']
    cdp.click(f'.item[data-id="{first}"]')
    width = cdp.rect(f'.item[data-id="{first}"]')['w']
    cdp.drag(f'.item[data-id="{first}"] .handle.right', -width * 0.3)
    cdp.wait(f'document.querySelector(\'.item[data-id="{first}"]\').getBoundingClientRect().width < {width * 0.85}', label='trimmed width')
    deadline = time.time() + 10
    while (trimmed := timeline(job)['tracks']['video'][0])['out'] >= 5.0:
        assert time.time() < deadline, f'trim did not reach the server; toast: {cdp.js("document.querySelector(\'#toast\').textContent")}; {trimmed}'
        time.sleep(0.2)
    print(f'  trim: out {clips_v1[0]["out"]} -> {trimmed["out"]}')

    # Split at the playhead with S, then undo with Ctrl+Z.
    cdp.click(f'.item[data-id="{first}"]', fx=0.5)
    cdp.click('#ruler', fx=cdp.js(f'(() => {{ const a = document.querySelector(\'.item[data-id="{first}"]\').getBoundingClientRect(), r = document.querySelector("#ruler").getBoundingClientRect(); return (a.x + a.width/2 - r.x) / r.width; }})()'))
    cdp.key('s', 'KeyS', 83)
    cdp.wait(f'{COUNT} === 3', label='split')
    time.sleep(0.5)
    cdp.key('z', 'KeyZ', 90, modifiers=2)
    cdp.wait(f'{COUNT} === 2', label='undo')
    time.sleep(0.5)
    cdp.key('Z', 'KeyZ', 90, modifiers=10)
    cdp.wait(f'{COUNT} === 3', label='redo')
    cdp.key('z', 'KeyZ', 90, modifiers=2)
    cdp.wait(f'{COUNT} === 2', label='undo again')
    print('  split / undo / redo ok')

    # Reorder V1 by dragging the second clip before the first, then undo.
    time.sleep(0.5)
    order = [c['id'] for c in timeline(job)['tracks']['video']]
    a, b = cdp.rect(f'.item[data-id="{order[0]}"]'), cdp.rect(f'.item[data-id="{order[1]}"]')
    cdp.drag(f'.item[data-id="{order[1]}"]', -(b['x'] + b['w'] / 2 - a['x'] - a['w'] / 4))
    cdp.wait(f'document.querySelector(".lane.l-video .item").dataset.id === "{order[1]}"', label='reorder')
    assert [c['id'] for c in timeline(job)['tracks']['video']] == order[::-1]
    time.sleep(0.5)
    cdp.key('z', 'KeyZ', 90, modifiers=2)
    cdp.wait(f'document.querySelector(".lane.l-video .item").dataset.id === "{order[0]}"', label='reorder undone')
    print('  reorder ok')

    # Inspector edit: transition on the second clip.
    cdp.click(f'.item[data-id="{order[1]}"]')
    cdp.wait('!!document.querySelector("#inspector select[data-key=transition]")', label='inspector')
    cdp.js('(() => { const s = document.querySelector("#inspector select[data-key=transition]"); s.value = "fade"; s.dispatchEvent(new Event("change")); })()')
    cdp.wait('!!document.querySelector(".junction:not(.cut)")', label='transition badge')
    assert timeline(job)['tracks']['video'][1]['transition']['type'] == 'fade'
    cdp.click('#addTextBtn')
    cdp.wait('!!document.querySelector(".lane.l-text .item")', label='text item')
    cdp.wait('document.fonts.status === "loaded"')
    time.sleep(1.0)
    assert cdp.js(NO_OVERFLOW)
    cdp.click('#ruler', fx=0.04)
    time.sleep(0.6)
    cdp.shot(shots / 'desktop-2-timeline-inspector.png')

    cdp.click('#guidesBtn')
    cdp.click('#playBtn')
    time.sleep(0.8)
    assert cdp.js('document.querySelector("#timecode").textContent !== "00:00:00"')
    cdp.click('#playBtn')
    cdp.click('#frameBtn')
    cdp.wait('!document.querySelector("#frameImage").hidden', timeout=90, label='accurate frame')
    time.sleep(0.3)
    cdp.shot(shots / 'desktop-3-accurate-frame-guides.png')
    cdp.click('#guidesBtn')

    # Agent cursors, mid-animation (fixture events).
    cdp.click('[data-side="agents"]')
    fixture = subprocess.Popen([sys.executable, '-c', FIXTURE, job], cwd=studio)
    cdp.wait('document.querySelectorAll(".cursor.on").length >= 2', label='two agent cursors')
    cdp.wait('document.querySelectorAll(".lane.l-captions .item").length === 3', label='captions cascade')
    time.sleep(0.12)
    cdp.shot(shots / 'desktop-4-agents-animating.png')
    cdp.wait(f'{COUNT} === 3', label='agent split')
    time.sleep(0.15)
    cdp.shot(shots / 'desktop-5-agents-split.png')
    assert fixture.wait(timeout=30) == 0
    cdp.wait('document.querySelectorAll(".agent.done").length >= 3', label='agents done')
    badges = cdp.js('[...document.querySelectorAll(".cursor .badge")].map(b => b.textContent)')
    assert badges and set(badges) == {'CLAUDE'}, badges
    assert cdp.js('[...document.querySelectorAll(".badge")].filter(b => b.offsetParent).every(b => b.offsetWidth > 20)'), 'collapsed badge'
    time.sleep(0.8)
    cdp.shot(shots / 'desktop-6-agents-done.png')

    # Session log and replay.
    cdp.click('[data-side="log"]')
    cdp.shot(shots / 'desktop-7-session-log.png')
    version = timeline(job)['version']
    cdp.click('#replayBtn')
    cdp.wait('!document.querySelector("#replayFlag").hidden', label='replay flag')
    time.sleep(2.5)
    cdp.shot(shots / 'desktop-8-replay.png')
    cdp.wait('document.querySelector("#replayFlag").hidden', timeout=90, label='replay end')
    cdp.wait(f'{COUNT} === 3', label='state restored after replay')
    assert timeline(job)['version'] == version, 'replay must not edit'

    # Real local assembly: genuine STAGE events from the deterministic pipeline.
    cdp.click('[data-lib="media"]')
    cdp.click('#makeBtn')
    cdp.wait('!document.querySelector("#assembleForm").closest("[hidden]")', label='create form')
    cdp.js('(() => { const d = document.querySelector("#durationInput"); d.value = 8; })()')
    cdp.shot(shots / 'desktop-9-assemble-form.png')
    cdp.click('#assembleBtn')
    cdp.wait(f'location.hash.slice(1).length === 12 && location.hash.slice(1) !== "{job}"', label='assemble job')
    auto = cdp.js('location.hash.slice(1)')
    cdp.wait('!document.querySelector("#stageProgress").hidden', timeout=120, label='stage progress')
    # A second video while the first renders: it waits in the queue and can be removed.
    waiting = api('/api/assemble', json.dumps({'mode': 'auto', 'files': ['harbor.mp4'], 'duration': 4, 'transcribe': False}).encode())
    assert waiting['queued'] == 1, waiting
    cdp.js(f'document.querySelector("#jobSelect").value = ""; location.hash = "{waiting["job"]}"')
    cdp.call('Page.reload')
    cdp.wait('document.body?.dataset.ready === "true" && document.querySelector("#queueBox")?.hidden === false', label='queue panel')
    assert cdp.js('document.querySelector("#jobState").textContent') == 'queued #1'
    cdp.shot(shots / 'desktop-10-queue.png')
    cdp.click('#queueList li:last-child .btn')
    cdp.wait('document.querySelector("#queueBox").hidden', label='removed from queue')
    cdp.js(f'(() => {{ const s = document.querySelector("#jobSelect"); s.value = "{auto}"; s.dispatchEvent(new Event("change")); }})()')
    cdp.wait(f'location.hash === "#{auto}"', label='back to the running job')
    print('  render queue ok')
    time.sleep(0.3)
    cdp.shot(shots / 'desktop-10-stage-running.png')
    cdp.wait('!!document.querySelector("#outputsBar a.dl")', timeout=300, label='outputs')
    time.sleep(1.5)
    assert cdp.js('[...document.querySelectorAll(".agent .badge")].every(b => b.textContent !== "CLAUDE")'), 'stage work shown as Claude'
    cdp.click('#renderModeBtn')
    cdp.click('#outputsBar .btn')
    time.sleep(1.0)
    cdp.shot(shots / 'desktop-11-rendered.png')
    cdp.click('#liveModeBtn')
    assert f'{auto}.mp4' in api(f'/api/jobs/{auto}')['outputs']

    # Claude mode stays blocked until consent is ticked (no run is started here).
    cdp.click('[data-lib="media"]')
    cdp.click('.media[data-name="harbor.mp4"] .pick input')      # the reload above cleared the selection
    cdp.click('[data-lib="assemble"]')
    if not cdp.js('document.querySelector("input[value=claude]").disabled'):
        cdp.js('document.querySelector("input[value=claude]").click()')
        assert cdp.js('document.querySelector("#assembleBtn").disabled && !document.querySelector("#consentBox").hidden')
        cdp.js('document.querySelector("#consentCheck").click()')
        assert cdp.js('!document.querySelector("#assembleBtn").disabled')
        cdp.js('document.querySelector("#consentCheck").click(); document.querySelector("input[value=auto]").click()')

    cdp.click('[data-lib="brand"]')
    time.sleep(0.4)
    cdp.js('document.querySelector("#brandForm").closest("details").open = true; document.querySelector("#brandName").value = "Test kit"')
    cdp.js('document.querySelector("#brandForm").requestSubmit()')
    cdp.wait('document.querySelectorAll("#brandList .card").length === 1', label='brand kit')
    cdp.js('document.querySelector("#templateName").value = "Test look"; document.querySelector("#templateForm").requestSubmit()')
    cdp.wait('document.querySelectorAll("#templateList .card").length === 1', label='template')
    time.sleep(0.3)
    cdp.shot(shots / 'desktop-12-brand.png')

    cdp.click('[data-lib="trends"]')
    time.sleep(0.4)
    cdp.js('document.querySelector("#trendForm").closest("details").open = true;'
           'document.querySelector("#trNiche").value = "coffee"; document.querySelector("#trAudience").value = "students";'
           'document.querySelector("#trendForm").requestSubmit()')
    cdp.wait('!document.querySelector("#evidenceFold").hidden', label='trend report')
    cdp.js('document.querySelector("#evidenceFold").open = true; document.querySelector("#evidenceForm").requestSubmit()')
    assert cdp.js('!document.querySelector("#evUrl").validity.valid && !document.querySelector("#evDate").validity.valid'), 'URL and date required'
    cdp.js('document.querySelector("#evUrl").value = "https://example.org/fixture"; document.querySelector("#evDate").value = new Date().toISOString().slice(0, 10);'
           'document.querySelector("#evPattern").value = "Fixture evidence entry"; document.querySelector("#evidenceForm").requestSubmit()')
    cdp.wait('document.querySelectorAll("#trendDetail .card").length === 1', label='evidence')
    cdp.js('document.querySelector("#trendForm").closest("details").open = false; document.querySelector("#evidenceFold").open = false')
    time.sleep(0.3)
    cdp.shot(shots / 'desktop-13-trends.png')
    cdp.click('[data-lib="media"]')

    # Studio view: toggle, console fed by the recorded log, Esc to leave.
    cdp.click('#studioBtn')
    cdp.wait('document.body.classList.contains("studio") && location.search === "?view=studio"', label='studio on')
    cdp.wait('document.querySelectorAll("#consoleList li").length > 0', label='console lines')
    assert cdp.js('[...document.querySelectorAll("#consoleList li[data-origin=stage] .badge")].every(b => b.textContent === "STAGE")')
    assert cdp.js(NO_OVERFLOW)
    time.sleep(0.8)
    cdp.shot(shots / 'desktop-14-studio.png')
    # A real render started from studio view streams into the console and ends on the new render.
    before = cdp.js('Number(document.querySelector("#consoleCount").textContent.match(/(\\d+) event/)[1])')
    cdp.click('#renderBtn')
    cdp.wait(f'Number(document.querySelector("#consoleCount").textContent.match(/(\\d+) event/)[1]) > {before} && !!document.querySelector("#consoleList .c-bar")', timeout=120, label='live console')
    cdp.wait('document.querySelector("#stopBtn").hidden && document.querySelector("#consoleState").textContent === "RECORDED" && document.querySelector("#renderedVideo").dataset.src?.startsWith("/output/")', timeout=300, label='studio final render')
    time.sleep(1.5)
    assert cdp.js('document.body.classList.contains("studio") && !document.querySelector("#renderedVideo").hidden')
    cdp.shot(shots / 'desktop-15-studio-after-render.png')
    cdp.key('Escape', 'Escape', 27)
    cdp.wait('!document.body.classList.contains("studio") && location.search === ""', label='studio off')

    print('tablet 1024x768')
    cdp.viewport(1024, 768)
    time.sleep(0.6)
    assert cdp.js(NO_OVERFLOW)
    cdp.click('#drawerBtn')
    time.sleep(0.5)
    cdp.shot(shots / 'tablet-drawer.png')
    cdp.click('#drawerBtn')

    print('mobile 390x844')
    cdp.viewport(390, 844, mobile=True)
    cdp.call('Page.navigate', url='about:blank')
    cdp.call('Page.navigate', url=f'{base}/#{job}')
    cdp.wait('document.body?.dataset.ready === "true"', label='mobile ready')
    cdp.wait(f'{COUNT} === 3', label='mobile timeline')
    time.sleep(1.0)
    for tab in ('media', 'preview', 'timeline', 'agents', 'inspector'):
        cdp.click(f'[data-mtab="{tab}"]')
        time.sleep(0.7)
        assert cdp.js(NO_OVERFLOW), f'horizontal overflow on {tab}'
        assert cdp.js('innerWidth') == 390, 'layout viewport grew'
        cdp.shot(shots / f'mobile-{tab}.png')
    cdp.click('[data-mtab="timeline"]')
    time.sleep(0.5)
    target = timeline(job)['tracks']['video'][0]
    cdp.click(f'.item[data-id="{target["id"]}"]', fx=0.3)
    time.sleep(0.3)
    w = cdp.rect(f'.item[data-id="{target["id"]}"]')['w']
    cdp.touch_drag(f'.item[data-id="{target["id"]}"] .handle.right', -w * 0.3)
    deadline = time.time() + 10
    while timeline(job)['tracks']['video'][0]['out'] >= target['out'] - 0.05:
        assert time.time() < deadline, 'touch trim did not reach the server'
        time.sleep(0.2)
    print('  touch trim ok')
    time.sleep(0.6)
    cdp.shot(shots / 'mobile-timeline-after-touch-trim.png')

    # Empty state on mobile (no project).
    cdp.call('Page.navigate', url='about:blank')
    cdp.call('Page.navigate', url=f'{base}/')
    cdp.wait('document.body?.dataset.ready === "true"', label='mobile empty')
    time.sleep(0.8)
    cdp.shot(shots / 'mobile-empty.png')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--shots', type=Path, default=Path(tempfile.gettempdir()) / 'vidrok-ui-shots')
    parser.add_argument('--chrome', default=os.environ.get('CHROME') or shutil.which('google-chrome') or shutil.which('chromium') or '/usr/bin/google-chrome')
    args = parser.parse_args()
    if not Path(args.chrome).exists() or not shutil.which('ffmpeg'):
        print('SKIP: Chrome or ffmpeg missing')
        return 0
    args.shots.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp = Path(tmp)
        studio = tmp / 'studio-copy'
        shutil.copytree(ROOT, studio, ignore=shutil.ignore_patterns('__pycache__', 'input', 'output', 'projects', 'library', '.venv', '.git'))
        for name in ('input', 'output', 'projects'):
            (studio / name).mkdir()
        (tmp / 'clips').mkdir()
        clips = make_clips(tmp / 'clips')
        port = free_port()
        base = f'http://127.0.0.1:{port}'
        log = (tmp / 'server.log').open('w')
        server = subprocess.Popen([sys.executable, '-m', 'studio.cli', 'serve', '--port', str(port)], cwd=studio, stdout=log, stderr=log)
        profile = tmp / 'profile'
        chrome = subprocess.Popen([args.chrome, '--headless=new', '--remote-debugging-port=0', f'--user-data-dir={profile}',
                                   '--no-first-run', *(['--no-sandbox'] if hasattr(os, 'geteuid') and os.geteuid() == 0 else []), '--disable-gpu', '--hide-scrollbars', '--mute-audio',
                                   '--autoplay-policy=no-user-gesture-required', 'about:blank'],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        cdp = None
        try:
            marker = profile / 'DevToolsActivePort'
            for _ in range(150):
                if marker.is_file() and marker.read_text().strip():
                    break
                time.sleep(0.1)
            debug = int(marker.read_text().split()[0])
            with urllib.request.urlopen(f'http://127.0.0.1:{debug}/json/list', timeout=15) as r:
                page = next(t for t in json.load(r) if t['type'] == 'page')
            cdp = CDP(page['webSocketDebuggerUrl'])
            run(cdp, base, studio, clips, args.shots)
            cdp.js('1')
            if cdp.errors:
                print('BROWSER ERRORS:', *cdp.errors, sep='\n  ')
                return 1
            print('PASS: browser end-to-end, zero console errors')
            return 0
        except Exception:
            if cdp:
                try:
                    cdp.shot(args.shots / 'failure.png')
                    print('BROWSER ERRORS:', *cdp.errors, sep='\n  ')
                except Exception:
                    pass
            print((tmp / 'server.log').read_text()[-3000:])
            raise
        finally:
            for proc in (chrome, server):
                proc.terminate()
                try:
                    proc.wait(10)
                except subprocess.TimeoutExpired:
                    proc.kill()


if __name__ == '__main__':
    sys.exit(main())
