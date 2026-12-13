#!/usr/bin/env python3
"""End-to-end test of oopuo against mock_cf.py + the real oopuo_static.py (no systemd, no public network).
Run: python3 tests/test_oopuo.py   (uses ~/srv/edge.oopuo.nl + the ce-website .htaccess as the sample site)"""
import http.client, json, os, shutil, stat, subprocess, sys, tempfile, time, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
T = Path(tempfile.mkdtemp(prefix='oopuo-test-'))
SK = HERE.parent / 'scripts'
OOPUO = [sys.executable, str(SK / 'oopuo.py')]
SITE = Path.home() / 'srv/edge.oopuo.nl'
HT = Path.home() / 'apps/ce-website/site/public/.htaccess'
TOKEN = 'testtoken_abcdefghijklmnopqrstuvwxyz0123'
H = T / 'home'
ENV = {**os.environ, 'OOPUO_TESTING': '1', 'OOPUO_CF_API': 'http://127.0.0.1:18799/client/v4', 'OOPUO_HOME': str(H),
       'OOPUO_ENV_FILE': str(T / 'test.env'), 'OOPUO_CF_DIR': str(T / 'cf'),
       'OOPUO_STATIC_LISTEN': '127.0.0.1:18796'}
ENV.pop('CLOUDFLARE_API_TOKEN', None)
ENV.pop('PYTHONPATH', None)
fails = []


def check(name, cond, detail=''):
    print(('PASS ' if cond else 'FAIL ') + name + ('' if cond else f'  <- {detail}'))
    if not cond:
        fails.append(name)


def run(*args, env=None):
    r = subprocess.run(OOPUO + list(args), env=env or ENV, capture_output=True, text=True, timeout=60)
    return r.returncode, (r.stdout + r.stderr).strip()


def state():
    return json.load(urllib.request.urlopen('http://127.0.0.1:18799/__state'))


def get(path, host='edge.oopuo.nl', method='GET', headers=None):
    c = http.client.HTTPConnection('127.0.0.1', 18796, timeout=10)
    c.request(method, path, headers={'Host': host, **(headers or {})})
    r = c.getresponse()
    body = r.read()
    c.close()
    return r.status, dict(r.getheaders()), body


for p in (H, T / 'cf'):
    shutil.rmtree(p, ignore_errors=True)
(T / 'test.env').write_text('OTHER=1\n')
mock = subprocess.Popen([sys.executable, str(HERE / 'mock_cf.py'), '18799'])
static = subprocess.Popen([sys.executable, str(SK / 'oopuo_static.py'), '--sites', str(H / 'sites.json'),
                           '--listen', '127.0.0.1:18796'], env=ENV)
time.sleep(1.2)
try:
    # 1. no token: desired state saved, served locally, nothing sent to Cloudflare
    rc, out = run('add', 'edge', '--dir', str(SITE), '--noindex', '--headers-from', str(HT), '--replace')
    check('add without token saves + serves locally', rc == 0 and 'local: edge.oopuo.nl -> 200' in out and 'automatically' in out, out)
    check('no Cloudflare mutation without token', state()['mutations'] == [], state()['mutations'])
    rc, out = run('autoinit')
    check('autoinit is a silent no-op without token', rc == 0 and out == '', out)

    # 2. static server behaviour
    s, h, b = get('/')
    check('static / 200 + noindex + CSP + HSTS', s == 200 and h.get('X-Robots-Tag') == 'noindex, nofollow'
          and "default-src 'self'" in h.get('Content-Security-Policy', '') and 'Strict-Transport-Security' in h, (s, h))
    check('static html no-cache + ETag', h.get('Cache-Control') == 'no-cache' and h.get('ETag'), h)
    s304, h304, b304 = get('/', headers={'If-None-Match': h['ETag']})
    check('If-None-Match -> 304 empty', s304 == 304 and b304 == b'' and 'Content-Length' not in h304, (s304, h304))
    s, h, _ = get('/nl?x=1')
    check('dir without slash -> 301 keeps query', s == 301 and h.get('Location') == '/nl/?x=1', (s, h))
    s, _, b = get('/nl/')
    check('/nl/ 200', s == 200 and b'lang="nl"' in b, s)
    s, _, b = get('/nope/')
    check('unknown path -> site 404.html', s == 404 and b'<html' in b.lower(), (s, b[:60]))
    for bad in ('/.htaccess', '/api/config.php', '/..%2f..%2f..%2fetc/passwd', '/%2e%2e/%2e%2e/etc/passwd', '/.git/config'):
        s, _, _ = get(bad)
        check(f'blocked {bad}', s == 404, s)
    css = next((SITE / '_astro').glob('*.css')).name
    s, h, b = get(f'/_astro/{css}', headers={'Accept-Encoding': 'gzip, br'})
    check('hashed css gzip + immutable', s == 200 and h.get('Content-Encoding') == 'gzip' and 'immutable' in h.get('Cache-Control', ''), h)
    s, h, b = get('/media/hero-720.webm', headers={'Range': 'bytes=0-1023'})
    check('range 0-1023 -> 206 1024B', s == 206 and len(b) == 1024 and h.get('Content-Range', '').startswith('bytes 0-1023/'), (s, h))
    size = (SITE / 'media/hero-720.webm').stat().st_size
    s, h, b = get('/media/hero-720.webm', headers={'Range': 'bytes=-100'})
    check('suffix range -> last 100B', s == 206 and len(b) == 100 and h.get('Content-Range') == f'bytes {size-100}-{size-1}/{size}', (s, h))
    s, h, _ = get('/media/hero-720.webm', headers={'Range': f'bytes={size + 5}-'})
    check('unsatisfiable range -> 416', s == 416, s)
    s, h, b = get('/', method='HEAD')
    check('HEAD -> 200 no body', s == 200 and b == b'' and int(h['Content-Length']) > 1000, (s, h.get('Content-Length')))
    s, _, _ = get('/', method='POST')
    check('POST -> 405', s == 405, s)
    s, _, b = get('/', host='nobody.oopuo.nl')
    check('unknown host -> 404', s == 404 and b == b'Unknown site\n', (s, b))
    c = http.client.HTTPConnection('127.0.0.1', 18796, timeout=10)
    codes = []
    for path in ('/', '/nl/', '/projects/'):
        c.request('GET', path, headers={'Host': 'edge.oopuo.nl'})
        r = c.getresponse(); r.read(); codes.append(r.status)
    c.close()
    check('keep-alive: 3 requests on one connection', codes == [200, 200, 200], codes)

    # 3. token lands -> autoinit creates tunnel, connector token, ingress, takes over edge in place
    (T / 'test.env').write_text(f'OTHER=1\nCLOUDFLARE_API_TOKEN="{TOKEN}"\n')
    rc, out = run('autoinit')
    st = state()
    ours = [t for t in st['tunnels'].values() if t['name'] == 'oopuo-web']
    check('autoinit ok', rc == 0 and '✅ Live: https://edge.oopuo.nl/ (200)' in out, out)
    check('one tunnel oopuo-web created', len(ours) == 1, st['tunnels'])
    tid = ours[0]['id'] if ours else 'x'
    tgt = f'{tid}.cfargotunnel.com'
    check('edge CNAME switched in place (PATCH r1)', st['dns']['r1']['content'] == tgt and st['dns']['r1']['proxied'], st['dns']['r1'])
    check('apex/other/mail untouched', st['dns']['r2']['content'] == 'dead-0000.cfargotunnel.com' and 'r6' in st['dns'] and 'r3' in st['dns'], st['dns'])
    ing = st['configs'].get(tid, {}).get('ingress', [])
    check('ingress = edge -> static, then 404', [(r.get('hostname'), r['service']) for r in ing] ==
          [('edge.oopuo.nl', 'http://127.0.0.1:18796'), (None, 'http_status:404')], ing)
    tok = T / 'cf' / 'oopuo-web.token'
    check('connector token 0600 in 0700 dir', tok.read_text() == f'eyJmock-{tid}' and stat.S_IMODE(tok.stat().st_mode) == 0o600
          and stat.S_IMODE((T / 'cf').stat().st_mode) == 0o700, oct(tok.stat().st_mode))
    puts = st['puts']
    rc, out = run('autoinit')
    check('second autoinit: no-op once initialized', rc == 0 and state()['puts'] == puts, out)
    rc, out = run('sync')
    check('sync idempotent (no PUT, dns ok)', rc == 0 and state()['puts'] == puts and 'edge.oopuo.nl: ok' in out, out)

    # 4. services, guards, conflicts
    rc, out = run('add', 'app', '--port', '3001')
    st = state()
    check('add service app', rc == 0 and any(r['name'] == 'app.oopuo.nl' and r['content'] == tgt for r in st['dns'].values()), out)
    check('ingress has app -> 3001', any(r.get('hostname') == 'app.oopuo.nl' and r['service'] == 'http://127.0.0.1:3001'
                                         for r in st['configs'][tid]['ingress']), st['configs'][tid])
    rc, out = run('add', 'db', '--port', '5432')
    check('sensitive port refused', rc != 0 and 'internal service' in out, out)
    n_mut = len(state()['mutations'])
    rc, out = run('add', 'taken', '--port', '3001')
    check('clash refused before any change', rc != 0 and 'A 5.6.7.8' in out and len(state()['mutations']) == n_mut
          and 'taken.oopuo.nl' not in json.loads((H / 'hosts.json').read_text()), out)
    rc, out = run('add', 'taken', '--port', '3001', '--replace')
    st = state()
    check('--replace deletes A+AAAA, creates CNAME', rc == 0 and 'r4' not in st['dns'] and 'r5' not in st['dns']
          and any(r['name'] == 'taken.oopuo.nl' and r['content'] == tgt for r in st['dns'].values()), out)
    rc, out = run('add', 'a.b', '--port', '3001')
    check('nested name refused', rc != 0 and 'one label' in out, out)

    # 5. removal + stale cleanup (mock ignores the content filter: only our own CNAMEs may go)
    rc, out = run('rm', 'app')
    st = state()
    check('rm app: DNS + ingress gone', rc == 0 and not any(r['name'] == 'app.oopuo.nl' for r in st['dns'].values())
          and not any(r.get('hostname') == 'app.oopuo.nl' for r in st['configs'][tid]['ingress']), out)
    urllib.request.urlopen(urllib.request.Request('http://127.0.0.1:18799/__seed', method='POST', data=json.dumps(
        {'id': 'r9', 'type': 'CNAME', 'name': 'stale.oopuo.nl', 'content': tgt, 'proxied': True}).encode()))
    rc, out = run('sync')
    st = state()
    check('sync removes stale own CNAME only', rc == 0 and 'r9' not in st['dns'] and 'r6' in st['dns'] and 'r2' in st['dns'], out)
    rc, out = run('ls')
    check('ls', rc == 0 and 'https://edge.oopuo.nl/  static:' in out and 'noindex' in out and 'taken.oopuo.nl' in out, out)
    rc, out = run('audit')
    check('audit shows tunnels + dead tunnel targets', rc == 0 and 'tunnel happy-tenant' in out and
          'oopuo.nl: CNAME dead-0000.cfargotunnel.com proxied -> tunnel happy-tenant (down)' in out, out)
    rc, out = run('status')
    check('status', rc == 0 and 'token: set' in out and tid in out, out)

    # 6. permission errors are explained
    env2 = {**ENV, 'OOPUO_HOME': str(T / 'home2'), 'OOPUO_CF_DIR': str(T / 'cf2')}
    shutil.rmtree(T / 'home2', ignore_errors=True)
    urllib.request.urlopen('http://127.0.0.1:18799/__toggle')
    rc, out = run('init', env=env2)
    check('missing tunnel permission explained', rc != 0 and 'Account > Cloudflare Tunnel > Edit' in out, out)
    urllib.request.urlopen('http://127.0.0.1:18799/__toggle')
    (T / 'bad.env').write_text('CLOUDFLARE_API_TOKEN=wrongtoken_abcdefghijklmnopqrstuvwxyz\n')
    rc, out = run('init', env={**env2, 'OOPUO_ENV_FILE': str(T / 'bad.env')})
    check('bad token explained (cached ids)', rc != 0 and 'rejected the token' in out and 'wrongtoken' not in out, out)
    shutil.rmtree(T / 'home2', ignore_errors=True)
    rc, out = run('init', env={**env2, 'OOPUO_ENV_FILE': str(T / 'bad.env')})
    check('bad token explained (fresh)', rc != 0 and 'rejected the token' in out and 'wrongtoken' not in out, out)

    # 6b. `check` / `token` say exactly which permission is missing (the real API returns [] without Zone Read)
    shutil.rmtree(T / 'home2', ignore_errors=True)
    rc, out = run('check', env=env2)
    check('check: all permissions', rc == 0 and '✓ sees zone oopuo.nl' in out and '✓ DNS access' in out
          and '✓ tunnel access' in out, out)
    urllib.request.urlopen('http://127.0.0.1:18799/__toggle?what=zone_read')
    rc, out = run('check', env=env2)
    check('check: missing Zone Read named', rc == 1 and 'Zone > Zone > Read' in out and '✓ tunnel access' in out, out)
    rc, out = run('init', env=env2)
    check('init: missing Zone Read named', rc != 0 and 'Zone > Zone > Read' in out, out)
    urllib.request.urlopen('http://127.0.0.1:18799/__toggle')
    rc, out = run('check', env=env2)
    check('check: missing both named', rc == 1 and 'Zone > Zone > Read' in out
          and 'Account > Cloudflare Tunnel > Edit' in out, out)
    (T / 'tok.env').write_text('')
    r = subprocess.run(OOPUO + ['token'], env={**env2, 'OOPUO_ENV_FILE': str(T / 'tok.env')}, input=TOKEN + '\n',
                       capture_output=True, text=True, timeout=60, start_new_session=True)
    out = (r.stdout + r.stderr).strip()
    check('token: saves + names missing permissions + promises retry', r.returncode == 0 and 'saved as CLOUDFLARE_API_TOKEN' in out
          and 'Zone > Zone > Read' in out and 'Account > Cloudflare Tunnel > Edit' in out and 'no need to paste again' in out
          and (T / 'tok.env').read_text() == f'CLOUDFLARE_API_TOKEN={TOKEN}\n' and TOKEN not in out, out)
    st2 = lambda: json.loads((T / 'home2' / 'state.json').read_text()) if (T / 'home2' / 'state.json').exists() else {}
    muts = len(state()['mutations'])
    rc, out = run('autoinit', env={**env2, 'OOPUO_ENV_FILE': str(T / 'tok.env')})
    check('autoinit waits quietly while a permission is missing', rc == 0 and 'Zone > Zone > Read' in out
          and len(state()['mutations']) == muts and not st2().get('initialized') and st2().get('last_error'), out)
    rc, out = run('status', env={**env2, 'OOPUO_ENV_FILE': str(T / 'tok.env')})
    check('status shows what it is waiting for', rc == 0 and 'last error:' in out and 'Zone > Zone > Read' in out, out)
    urllib.request.urlopen('http://127.0.0.1:18799/__toggle?what=zone_read')   # nano fixes the token in Cloudflare
    urllib.request.urlopen('http://127.0.0.1:18799/__toggle')
    rc, out = run('autoinit', env={**env2, 'OOPUO_ENV_FILE': str(T / 'tok.env')})
    check('permissions fixed later -> next retry goes live, no re-paste', rc == 0 and '✅ Live' in out
          and st2().get('initialized') and not st2().get('last_error'), out)
    rc, out = run('autoinit', env={**env2, 'OOPUO_ENV_FILE': str(T / 'tok.env')})
    check('retry path reports only once', rc == 0 and out == '', out)
    rc, out = run('check', env={**env2, 'OOPUO_ENV_FILE': str(T / 'bad.env')})
    check('check: bad token rejected', rc != 0 and 'rejected the token' in out and 'wrongtoken' not in out, out)
    shutil.rmtree(T / 'home2', ignore_errors=True)
    r = subprocess.run(OOPUO + ['token'], env={**env2, 'OOPUO_ENV_FILE': str(T / 'tok.env')}, input=TOKEN + '\n',
                       capture_output=True, text=True, timeout=60, start_new_session=True)
    out = (r.stdout + r.stderr).strip()
    check('token: good token saved then init', r.returncode == 0 and 'saved as CLOUDFLARE_API_TOKEN' in out
          and (T / 'tok.env').read_text() == f'CLOUDFLARE_API_TOKEN={TOKEN}\n' and 'connected' in out, out)

    rc, out = run('autoinit', env={**env2, 'OOPUO_ENV_FILE': str(T / 'tok.env')})
    check('autoinit still reports after `token` already ran init', rc == 0 and '✅ Live' in out, out)
    rc, out = run('autoinit', env={**env2, 'OOPUO_ENV_FILE': str(T / 'tok.env')})
    check('autoinit reports only once', rc == 0 and out == '', out)

    # 7. .env writer (same contract as Hermes)
    sys.path.insert(0, str(SK))
    os.environ.update({k: v for k, v in ENV.items() if k.startswith('OOPUO_')})
    import importlib
    oo = importlib.import_module('oopuo')
    (T / 'w.env').write_text('A=1\nCLOUDFLARE_API_TOKEN=old\nB=2\n')
    oo.ENV_FILE = T / 'w.env'
    oo.save_env('CLOUDFLARE_API_TOKEN', 'new_value')
    txt = (T / 'w.env').read_text()
    check('save_env replaces line, keeps others, 0600', txt == 'A=1\nB=2\nCLOUDFLARE_API_TOKEN=new_value\n'
          and stat.S_IMODE((T / 'w.env').stat().st_mode) == 0o600, txt)
finally:
    mock.terminate(); static.terminate()
    shutil.rmtree(T, ignore_errors=True)
print(f'\n{len(fails)} failed' if fails else '\nALL PASS')
sys.exit(1 if fails else 0)
