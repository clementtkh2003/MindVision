"""Screenshots of the running MindVision app for the A0 poster, taken with Edge headless over the DevTools protocol
(the same way as Documentation/diagrams/src/capture_client_page.py). Use the throwaway walkthrough database
(launch configuration mindvision-walkthrough on port 5050), never the live one.
Run: webapp/venv/Scripts/python.exe -I Submission/sources/capture_poster_shots.py <out_dir> [--base=http://localhost:5050]"""
import base64, json, os, subprocess, sys, tempfile, time, urllib.request
import simple_websocket

opts = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
OUT_DIR = [a for a in sys.argv[1:] if not a.startswith('--')][0]
BASE = opts.get('base', 'http://localhost:5050')
EDGE = next(p for p in (r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
                        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe') if os.path.exists(p))
SEED = {'counselor': ('counselor@mindvision.com', 'counselor123'), 'client': ('client@mindvision.com', 'client123'),
        'admin': ('admin@mindvision.com', 'admin123')}

# name, role, path, viewport width, viewport height, seconds to wait, optional script run before the shot
SHOTS = [
    ('poster_counselor_dashboard', 'counselor', '/counselor_dashboard', 1440, 1250, 5, None),
    ('poster_client_dashboard', 'client', '/client_dashboard', 1280, 1000, 5,
     "(() => { const m = document.getElementById('demographicModal'); if (m) m.style.display = 'none';"
     " return m ? 'closed' : 'none'; })()"),
    ('poster_client_record', 'counselor', '/client/1', 1280, 860, 7, None),
]
if opts.get('only'):
    SHOTS = [s for s in SHOTS if s[0] in opts['only'].split(',')]


def shoot(name, role, path, w, h, wait, script, port):
    prof = tempfile.mkdtemp(prefix='mv_poster_')
    proc = subprocess.Popen([EDGE, '--headless=new', f'--remote-debugging-port={port}', f'--user-data-dir={prof}',
                             '--no-first-run', '--hide-scrollbars', f'--window-size={w},{h}', 'about:blank'],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            try:
                pages = json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/json'))
                ws_url = next(p['webSocketDebuggerUrl'] for p in pages if p.get('type') == 'page')
                break
            except Exception:
                time.sleep(0.2)
        ws = simple_websocket.Client.connect(ws_url)
        n = [0]

        def cdp(method, **params):
            n[0] += 1
            ws.send(json.dumps({'id': n[0], 'method': method, 'params': params}))
            while True:
                msg = json.loads(ws.receive())
                if msg.get('id') == n[0]:
                    if 'error' in msg:
                        raise RuntimeError(f'{method}: {msg["error"]}')
                    return msg.get('result', {})

        def js(expr):
            r = cdp('Runtime.evaluate', expression=expr, awaitPromise=True, returnByValue=True)
            return r.get('result', {}).get('value')

        cdp('Emulation.setDeviceMetricsOverride', width=w, height=h, deviceScaleFactor=2, mobile=False)
        cdp('Page.enable')
        cdp('Page.navigate', url=f'{BASE}/login')
        time.sleep(2)
        email, pw = SEED[role]
        status = js("fetch('/login',{method:'POST',headers:{'Content-Type':'application/json'},"
                    f"body:JSON.stringify({{email:{json.dumps(email)},password:{json.dumps(pw)}}})}}).then(r=>r.status)")
        cdp('Page.navigate', url=f'{BASE}{path}')
        time.sleep(wait)
        if script:
            print(name, 'script', js(script))
            time.sleep(1.5)
        shot = cdp('Page.captureScreenshot', format='png')
        out = os.path.join(OUT_DIR, name + '.png')
        with open(out, 'wb') as f:
            f.write(base64.b64decode(shot['data']))
        print(name, 'login', status, 'saved', out)
        ws.close()
    finally:
        proc.terminate()


os.makedirs(OUT_DIR, exist_ok=True)
for i, s in enumerate(SHOTS):
    shoot(*s, port=9340 + i)
