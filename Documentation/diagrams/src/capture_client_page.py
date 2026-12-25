"""Takes the report's screenshot of a journal on the counselor's client page (Figure 5.2a) with Edge headless over the
DevTools protocol: signs in as the seed counselor on a running server, opens /client/<id>, and saves the card of the
newest journal at 2x to Documentation/diagrams/fig5_2a_client_journal_profile.png. Use a throwaway database
(mindvision-walkthrough on port 5050), never the live one.
Run: webapp/venv/Scripts/python.exe -I Documentation/diagrams/src/capture_client_page.py [--base=http://localhost:5050] [--client=1]
     and, for the level guide (Figure 5.2b), add --hover=Depression --out=fig5_2b_level_guide.png"""
import base64, json, os, subprocess, sys, tempfile, time, urllib.request
import simple_websocket

opts = dict(a[2:].split('=', 1) for a in sys.argv[1:] if a.startswith('--') and '=' in a)
BASE = opts.get('base', 'http://localhost:5050')
CLIENT = opts.get('client', '1')
HOVER = opts.get('hover')
OUT = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                   opts.get('out', 'fig5_2a_client_journal_profile.png'))
EDGE = next(p for p in (r'C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe',
                        r'C:\Program Files\Microsoft\Edge\Application\msedge.exe') if os.path.exists(p))
PORT = 9333
prof = tempfile.mkdtemp(prefix='mv_cdp_')
proc = subprocess.Popen([EDGE, '--headless=new', f'--remote-debugging-port={PORT}', f'--user-data-dir={prof}',
                         '--no-first-run', '--hide-scrollbars', '--window-size=918,2600', 'about:blank'],
                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    for _ in range(50):
        try:
            pages = json.load(urllib.request.urlopen(f'http://127.0.0.1:{PORT}/json'))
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

    cdp('Emulation.setDeviceMetricsOverride', width=918, height=2600, deviceScaleFactor=2, mobile=False)
    cdp('Page.enable')
    cdp('Page.navigate', url=f'{BASE}/login')
    time.sleep(2)
    print('login', js("fetch('/login',{method:'POST',headers:{'Content-Type':'application/json'},"
                      "body:JSON.stringify({email:'counselor@mindvision.com',password:'counselor123'})}).then(r=>r.status)"))
    cdp('Page.navigate', url=f'{BASE}/client/{CLIENT}')
    time.sleep(6)
    # the newest journal's card: the first .profile block's enclosing record card
    rect = js("""(() => {
        const prof = document.querySelector('.profile-block, .journal-profile, [data-profile]') ||
                     [...document.querySelectorAll('canvas')][1];
        let card = prof; while (card && !(card.className||'').toString().match(/list-item/)) card = card.parentElement;
        card = card || prof; card.scrollIntoView({block:'start'});
        const r = card.getBoundingClientRect();
        return {x: r.left + window.scrollX, y: r.top + window.scrollY, w: r.width, h: r.height, cls: card.className};
    })()""")
    print('card', rect)
    if HOVER:
        print('hover', js(f"""(() => {{
            const c = [...document.querySelectorAll('canvas')].find(cv => window.Chart && Chart.getChart(cv) &&
                Chart.getChart(cv).data.labels.includes({json.dumps(HOVER)}));
            if (!c) return 'no chart';
            const ch = Chart.getChart(c); const i = ch.data.labels.indexOf({json.dumps(HOVER)});
            const el = ch.getDatasetMeta(0).data[i]; const b = c.getBoundingClientRect();
            const at = {{clientX: b.left + el.x - 5, clientY: b.top + el.y, bubbles: true}};
            c.dispatchEvent(new MouseEvent('mousemove', at));
            c.dispatchEvent(new MouseEvent('click', at));   // pinned, so it stays open while the shot is taken
            return 'ok';
        }})()"""))
        time.sleep(1.5)
        # the shot covers the open guide only
        rect = js("""(() => {
            const pop = document.querySelector('.level-pop.show'); if (!pop) return null;
            pop.scrollIntoView({block: 'center'});
            const r = pop.getBoundingClientRect(), pad = 8;
            return {x: r.left - pad + window.scrollX, y: r.top - pad + window.scrollY, w: r.width + 2 * pad, h: r.height + 2 * pad};
        })()""")
        print('guide', rect)
    shot = cdp('Page.captureScreenshot', format='png', captureBeyondViewport=not HOVER,
               clip={'x': rect['x'], 'y': rect['y'], 'width': rect['w'], 'height': rect['h'], 'scale': 1})
    with open(OUT, 'wb') as f:
        f.write(base64.b64decode(shot['data']))
    print('saved', OUT)
    ws.close()
finally:
    proc.terminate()
