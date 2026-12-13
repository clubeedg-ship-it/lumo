#!/usr/bin/env python3
"""oopuo: publish local sites and apps at <name>.oopuo.nl through ONE shared Cloudflare tunnel on this server.

  oopuo add <name> --dir PATH [--noindex] [--headers-from FILE] [--replace]    static folder
  oopuo add <name> --port N | --url http://127.0.0.1:N [--replace]            running app/service
  oopuo rm <name>      oopuo ls      oopuo status      oopuo audit
  oopuo sync           oopuo init    oopuo token       oopuo check      oopuo autoinit [--install ...]

Desired state lives in ~/srv/oopuo/hosts.json; `sync` makes Cloudflare match it: ingress rules on the remotely
managed tunnel "oopuo-web" (applied live by cloudflared, no restart) plus one proxied CNAME
<name>.oopuo.nl -> <tunnel-id>.cfargotunnel.com per host. Static folders are served by oopuo_static.py
(one process, routed by Host header) on 127.0.0.1:8796. cloudflared runs as user unit oopuo-tunnel.service.

Credential: CLOUDFLARE_API_TOKEN (environment or ~/.hermes/.env) with three permissions:
  Zone > Zone > Read + Zone > DNS > Edit (zone oopuo.nl)   and   Account > Cloudflare Tunnel > Edit.
`oopuo check` shows which of them a token has.
"""
import argparse, fcntl, getpass, http.client, json, os, re, shutil, socket, ssl, subprocess, sys, tempfile, time
import urllib.error, urllib.parse, urllib.request
from contextlib import contextmanager
from pathlib import Path

ZONE = os.environ.get('OOPUO_ZONE', 'oopuo.nl')
TUNNEL = os.environ.get('OOPUO_TUNNEL', 'oopuo-web')
API = os.environ.get('OOPUO_CF_API', 'https://api.cloudflare.com/client/v4').rstrip('/')
HOME = Path.home()
DIR = Path(os.environ.get('OOPUO_HOME', HOME / 'srv' / 'oopuo'))
HOSTS, STATE, SITES, LOCK = DIR / 'hosts.json', DIR / 'state.json', DIR / 'sites.json', DIR / '.lock'
ENV_FILE = Path(os.environ.get('OOPUO_ENV_FILE', HOME / '.hermes' / '.env'))
CF_DIR = Path(os.environ.get('OOPUO_CF_DIR', HOME / '.cloudflared'))
CONNECTOR_TOKEN = CF_DIR / f'{TUNNEL}.token'
STATIC_LISTEN = os.environ.get('OOPUO_STATIC_LISTEN', '127.0.0.1:8796')
STATIC_ORIGIN = f'http://{STATIC_LISTEN}'
METRICS = '127.0.0.1:20251'
UNIT_DIR = HOME / '.config' / 'systemd' / 'user'
HERE = Path(__file__).resolve().parent
TESTING = os.environ.get('OOPUO_TESTING') == '1'          # no systemd, no public probes
LABEL = re.compile(r'^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$')
# Internal services on this server that must never be exposed by accident (DBs, caches, admin APIs, memory, metrics).
SENSITIVE_PORTS = {22, 25, 53, 2019, 3000, 3030, 3100, 3101, 3306, 5432, 5433, 6379, 6381, 8770, 8777, 8888, 9000,
                   9119, 9190, 9191, 11434, 15432, 18123, 19000, 20241, 20251, 27017, 45917}


class CFError(Exception):
    pass


class TokenRejected(CFError):
    pass


class CFNetworkError(CFError):
    pass


TOKEN_ERROR_CODES = {1000, 6003, 6111, 9103, 9106, 9109, 10001}   # invalid / malformed / expired / revoked token


def die(msg, code=1):
    print(f'oopuo: {msg}', file=sys.stderr)
    sys.exit(code)


def now():
    return time.strftime('%Y-%m-%dT%H:%M:%SZ', time.gmtime())


def load(path, default):
    try:
        return json.loads(Path(path).read_text())
    except FileNotFoundError:
        return default


def save(path, obj, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f'.{path.name}.', suffix='.tmp')
    with os.fdopen(fd, 'w') as f:
        json.dump(obj, f, indent=2, sort_keys=True)
        f.write('\n')
    os.chmod(tmp, mode)
    os.replace(tmp, path)


@contextmanager
def locked():
    DIR.mkdir(parents=True, exist_ok=True)
    with open(LOCK, 'w') as f:
        fcntl.flock(f, fcntl.LOCK_EX)
        yield


def env_value(name):
    value = os.environ.get(name, '').strip()
    if value:
        return value
    try:
        for line in ENV_FILE.read_text().splitlines():
            m = re.match(rf'\s*(?:export\s+)?{name}\s*=\s*(.*)$', line)
            if m:
                value = m.group(1).strip()
                if len(value) >= 2 and value[0] == value[-1] and value[0] in '"\'':
                    value = value[1:-1]
    except FileNotFoundError:
        pass
    return value.strip() or None


# ---------------------------------------------------------------- Cloudflare API
def cf_call(method, path, body=None, params=None):
    token = env_value('CLOUDFLARE_API_TOKEN')
    if not token:
        raise CFError('CLOUDFLARE_API_TOKEN is not set (put it in via the Hermes CLI as usual, or run `oopuo token`)')
    url = API + path + ('?' + urllib.parse.urlencode(params) if params else '')
    req = urllib.request.Request(url, method=method, data=None if body is None else json.dumps(body).encode(),
                                 headers={'Authorization': f'Bearer {token}', 'Content-Type': 'application/json',
                                          'User-Agent': 'oopuo/1.0'})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            out = json.load(r)
    except urllib.error.HTTPError as e:
        try:
            out = json.load(e)
        except Exception:
            raise CFNetworkError(f'{method} {path}: HTTP {e.code}') from None
    except (urllib.error.URLError, OSError) as e:
        raise CFNetworkError(f'{method} {path}: {getattr(e, "reason", e)}') from None
    if not out.get('success'):
        errors = out.get('errors') or []
        text = '; '.join(f"{x.get('code')} {x.get('message')}" for x in errors) or 'request failed'
        if any(x.get('code') in TOKEN_ERROR_CODES for x in errors):
            raise TokenRejected(f'Cloudflare rejected the token (invalid, expired or revoked): {text}')
        raise CFError(f'{method} {path}: {text}')
    return out


def cf(method, path, body=None, params=None):
    return cf_call(method, path, body, params).get('result')


def cf_all(path, params=None):
    out, page = [], 1
    while True:
        r = cf_call('GET', path, params={**(params or {}), 'page': page, 'per_page': 100})
        out += r.get('result') or []
        if page >= ((r.get('result_info') or {}).get('total_pages') or 1):
            return out
        page += 1


def zone_ids():
    st = load(STATE, {})
    if not (st.get('zone_id') and st.get('account_id')):
        try:
            zones = cf('GET', '/zones', params={'name': ZONE})
        except TokenRejected:
            raise
        except CFError as e:
            raise CFError(f'{e} -> the token needs Zone > Zone > Read on {ZONE} (`oopuo check` for details)') from None
        if not zones:
            raise CFError(f'zone {ZONE} is not visible to this token: it needs Zone > Zone > Read on {ZONE} '
                          f'(`oopuo check` for details)')
        st.update(zone_id=zones[0]['id'], account_id=zones[0]['account']['id'])
        save(STATE, st)
    return st


def ids(create=False):
    st = zone_ids()
    if not st.get('tunnel_id'):
        acc = st['account_id']
        try:
            found = cf('GET', f'/accounts/{acc}/cfd_tunnel', params={'name': TUNNEL, 'is_deleted': 'false'}) or []
            found = [t for t in found if t.get('name') == TUNNEL and not t.get('deleted_at')]
        except TokenRejected:
            raise
        except CFError as e:
            raise CFError(f'{e} -> the token needs Account > Cloudflare Tunnel > Edit') from None
        if found:
            tunnel = found[0]
        elif create:
            tunnel = cf('POST', f'/accounts/{acc}/cfd_tunnel', {'name': TUNNEL, 'config_src': 'cloudflare'})
            print(f'created tunnel {TUNNEL} ({tunnel["id"]})')
        else:
            raise CFError(f'tunnel {TUNNEL} does not exist yet: run `oopuo init`')
        if tunnel.get('config_src') == 'local':
            raise CFError(f'tunnel {TUNNEL} exists but is locally managed; oopuo needs a remotely managed tunnel')
        st['tunnel_id'] = tunnel['id']
        save(STATE, st)
    return st


def target(st):
    return f"{st['tunnel_id']}.cfargotunnel.com"


def ingress(hosts):
    rules = []
    for host in sorted(hosts):
        rule = {'hostname': host, 'service': hosts[host]['service']}
        if rule['service'].startswith('https://'):
            rule['originRequest'] = {'noTLSVerify': True}
        rules.append(rule)
    return rules + [{'service': 'http_status:404'}]


def _norm(rules):
    return [{k: r[k] for k in ('hostname', 'service', 'originRequest') if r.get(k)} for r in rules or []]


def sync_ingress(st, hosts):
    path = f"/accounts/{st['account_id']}/cfd_tunnel/{st['tunnel_id']}/configurations"
    current = cf('GET', path) or {}
    want = ingress(hosts)
    if _norm((current.get('config') or {}).get('ingress')) == _norm(want):
        return False
    cf('PUT', path, {'config': {'ingress': want}})
    return True


def sync_dns(st, host, entry):
    zone, tgt = st['zone_id'], target(st)
    records = cf('GET', f'/zones/{zone}/dns_records', params={'name': host}) or []
    records = [r for r in records if r.get('name') == host]
    mine = [r for r in records if r['type'] == 'CNAME' and r['content'] == tgt]
    if mine:
        if not mine[0].get('proxied'):
            cf('PATCH', f"/zones/{zone}/dns_records/{mine[0]['id']}", {'proxied': True})
        return 'ok'
    clash = [r for r in records if r['type'] in ('A', 'AAAA', 'CNAME')]
    desc = ', '.join(f"{r['type']} {r['content']}" for r in clash)
    if clash and not entry.get('replace'):
        raise CFError(f'{host} already points elsewhere ({desc}); add it again with --replace to take it over')
    record = {'type': 'CNAME', 'name': host, 'content': tgt, 'proxied': True, 'ttl': 1, 'comment': f'oopuo tunnel {TUNNEL}'}
    if len(clash) == 1 and clash[0]['type'] == 'CNAME':
        cf('PATCH', f"/zones/{zone}/dns_records/{clash[0]['id']}", record)   # switch in place, no gap
    else:
        for r in clash:
            cf('DELETE', f"/zones/{zone}/dns_records/{r['id']}")
        cf('POST', f'/zones/{zone}/dns_records', record)
    return f'replaced {desc}' if clash else 'created'


def drop_dns(st, host):
    zone, tgt = st['zone_id'], target(st)
    for r in cf('GET', f'/zones/{zone}/dns_records', params={'name': host}) or []:
        if r.get('name') == host and r['type'] == 'CNAME' and r['content'] == tgt:
            cf('DELETE', f"/zones/{zone}/dns_records/{r['id']}")


def sync():
    """Make Cloudflare match hosts.json. Returns ({host: result}, [errors])."""
    hosts = load(HOSTS, {})
    st = ids()
    results, errors = {}, []
    if sync_ingress(st, hosts):
        results['(ingress)'] = 'updated'
    for host, entry in sorted(hosts.items()):
        try:
            results[host] = sync_dns(st, host, entry)
        except CFError as e:
            results[host] = 'ERROR'
            errors.append(str(e))
    tgt = target(st)   # records still pointing at our tunnel for hosts that were removed
    for r in cf_all(f"/zones/{st['zone_id']}/dns_records", params={'type': 'CNAME', 'content': tgt}):
        if r['type'] == 'CNAME' and r['content'] == tgt and r['name'] not in hosts:
            cf('DELETE', f"/zones/{st['zone_id']}/dns_records/{r['id']}")
            results[r['name']] = 'removed (no longer published)'
    return results, errors


# ---------------------------------------------------------------- local services
def units():
    cloudflared = shutil.which('cloudflared') or '/usr/local/bin/cloudflared'
    return {
        'oopuo-static.service': f"""[Unit]
Description=oopuo static sites for *.{ZONE} (Host-routed, {STATIC_LISTEN})
After=network-online.target

[Service]
ExecStart=/usr/bin/python3 {HERE / 'oopuo_static.py'} --sites {SITES} --listen {STATIC_LISTEN}
Restart=always
RestartSec=2

[Install]
WantedBy=default.target
""",
        'oopuo-tunnel.service': f"""[Unit]
Description=Cloudflare tunnel {TUNNEL}: public *.{ZONE} hostnames managed by oopuo
After=network-online.target oopuo-static.service

[Service]
ExecStart={cloudflared} --no-autoupdate tunnel --metrics {METRICS} run --token-file {CONNECTOR_TOKEN}
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
""",
    }


def systemctl(*a, check=True):
    if TESTING:
        return subprocess.CompletedProcess(a, 0, 'active\n', '')
    return subprocess.run(['systemctl', '--user', *a], capture_output=True, text=True, check=check)


def ensure_unit(name, text=None, restart=False, activate=True):
    if TESTING:
        return
    text = text or units()[name]
    path = UNIT_DIR / name
    changed = not path.exists() or path.read_text() != text
    if changed:
        UNIT_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(text)
        systemctl('daemon-reload')
    if activate:
        systemctl('enable', name)
        systemctl('restart' if changed or restart else 'start', name)


def write_sites(hosts):
    table = {h: {k: e.get(k) for k in ('dir', 'noindex', 'headers_from')} for h, e in hosts.items() if e['kind'] == 'static'}
    save(SITES, table)
    if table:
        ensure_unit('oopuo-static.service')


def write_secret(path, value):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(path.parent, 0o700)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w') as f:
        f.write(value.strip())
    os.chmod(path, 0o600)


def connector_ready(timeout=90):
    if TESTING:
        return 4
    end = time.time() + timeout
    while time.time() < end:
        try:
            with urllib.request.urlopen(f'http://{METRICS}/ready', timeout=5) as r:
                return json.load(r).get('readyConnections', 1) or 1
        except Exception:
            time.sleep(2)
    return 0


def init():
    st = ids(create=True)
    fresh = False
    if not CONNECTOR_TOKEN.exists() or not CONNECTOR_TOKEN.read_text().strip():
        write_secret(CONNECTOR_TOKEN, cf('GET', f"/accounts/{st['account_id']}/cfd_tunnel/{st['tunnel_id']}/token"))
        fresh = True
    write_sites(load(HOSTS, {}))
    ensure_unit('oopuo-tunnel.service', restart=fresh)
    connections = connector_ready()
    if not connections:
        raise CFError('cloudflared did not connect (see: journalctl --user -u oopuo-tunnel -n 50)')
    st = load(STATE, {})
    st['initialized'] = st.get('initialized') or now()
    st.pop('last_error', None)
    save(STATE, st)
    return connections


def edge_ips():
    """Cloudflare edge IPs that serve this zone (the apex is proxied); see probe()."""
    try:
        return sorted({ai[4][0] for ai in socket.getaddrinfo(ZONE, 443, socket.AF_INET, socket.SOCK_STREAM)})[:2]
    except OSError:
        return []


class PinnedHTTPS(http.client.HTTPSConnection):
    """HTTPS to a fixed IP with SNI + certificate check for the real hostname (like curl --resolve)."""
    def __init__(self, host, ip, timeout):
        super().__init__(host, 443, timeout=timeout, context=ssl.create_default_context())
        self.ip = ip

    def connect(self):
        self.sock = self._context.wrap_socket(socket.create_connection((self.ip, 443), self.timeout),
                                              server_hostname=self.host)


def fetch_status(host, ip=None):
    conn = PinnedHTTPS(host, ip, 15) if ip else http.client.HTTPSConnection(host, 443, timeout=15)
    try:
        conn.request('GET', '/', headers={'User-Agent': 'oopuo-check/1.0'})
        r = conn.getresponse()
        return r.status, (r.getheader('server') or '').lower()
    finally:
        conn.close()


def probe(host, tries=1, delay=5):
    """Public HTTP status of https://host/ (0 = no answer). Asks Cloudflare's edge directly: right after a record is
    created this server's resolver can cache 'no such name' for up to 30 min, while the rest of the world sees it."""
    if TESTING:
        return 200
    code = 0
    for i in range(tries):
        for ip in edge_ips() + [None]:
            try:
                code, server = fetch_status(host, ip)
                if ip and server != 'cloudflare':      # apex not on Cloudflare's proxy: that IP proves nothing
                    code = 0
            except Exception:
                code = 0
            if code:
                break
        if code and code < 500:
            return code
        if i < tries - 1:
            time.sleep(delay)
    return code

def local_check(url, host=None):
    try:
        req = urllib.request.Request(url, headers={'Host': host} if host else {})
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status
    except urllib.error.HTTPError as e:
        return e.code
    except Exception:
        return 0


def fqdn(name):
    n = name.strip().lower().rstrip('.')
    if n in ('@', ZONE):
        return ZONE
    if n.endswith('.' + ZONE):
        n = n[:-len(ZONE) - 1]
    if not LABEL.match(n):
        die(f'invalid name {name!r}: use one label such as "edge" (a-z, 0-9, -); '
            f'deeper names are not covered by the free {ZONE} certificate')
    return f'{n}.{ZONE}'


# ---------------------------------------------------------------- commands
def cmd_add(a):
    host = fqdn(a.name)
    if bool(a.dir) + bool(a.port) + bool(a.url) != 1:
        die('give exactly one of --dir, --port, --url')
    with locked():
        hosts = load(HOSTS, {})
        if a.dir:
            d = Path(a.dir).expanduser().resolve()
            if not d.is_dir():
                die(f'{d} is not a directory')
            headers_from = str(Path(a.headers_from).expanduser().resolve()) if a.headers_from else None
            if headers_from and not Path(headers_from).is_file():
                die(f'{a.headers_from} not found')
            entry = {'kind': 'static', 'dir': str(d), 'noindex': bool(a.noindex), 'headers_from': headers_from,
                     'service': STATIC_ORIGIN}
        else:
            url = a.url or f'http://127.0.0.1:{a.port}'
            u = urllib.parse.urlparse(url)
            if u.scheme not in ('http', 'https') or not u.hostname:
                die('--url must look like http://127.0.0.1:3001')
            port = u.port or (443 if u.scheme == 'https' else 80)
            if u.hostname in ('127.0.0.1', 'localhost', '::1') and port in SENSITIVE_PORTS and not a.allow_sensitive:
                die(f"port {port} is an internal service on this server; expose it only with nano's explicit OK "
                    '(--allow-sensitive)')
            entry = {'kind': 'service', 'service': url.rstrip('/')}
        old = hosts.get(host, {})
        entry['replace'] = bool(a.replace or old.get('replace'))
        st = load(STATE, {})
        if env_value('CLOUDFLARE_API_TOKEN') and st.get('tunnel_id') and not entry['replace']:
            try:   # refuse before touching anything when the name already points somewhere else
                recs = [r for r in cf('GET', f"/zones/{st['zone_id']}/dns_records", params={'name': host}) or []
                        if r.get('name') == host and r['type'] in ('A', 'AAAA', 'CNAME') and r['content'] != target(st)]
            except CFError as e:
                die(str(e))
            if recs:
                die(f"{host} already points elsewhere ({', '.join(r['type'] + ' ' + r['content'] for r in recs)}); "
                    'add --replace to take it over')
        entry['added'] = old.get('added') or now()
        hosts[host] = entry
        save(HOSTS, hosts)
        write_sites(hosts)
        if entry['kind'] == 'static':
            code = 0
            for _ in range(10):
                code = local_check(STATIC_ORIGIN + '/', host)
                if code:
                    break
                time.sleep(0.5)
            print(f'local: {host} -> {code or "static server not answering"}')
        elif not local_check(entry['service'] + '/'):
            print(f"warning: nothing answers at {entry['service']} yet (the route is created anyway)")
        if not env_value('CLOUDFLARE_API_TOKEN'):
            print(f'{host}: saved. It goes public automatically once CLOUDFLARE_API_TOKEN is set.')
            return 0
        try:
            if not load(STATE, {}).get('initialized'):
                init()
            results, errors = sync()
        except CFError as e:
            die(str(e))
    if errors:
        die('; '.join(errors))
    code = probe(host, tries=12)
    print(f'https://{host}/ -> {code or "no answer"} (dns: {results.get(host)})')
    return 0 if code and code < 500 else 1


def cmd_rm(a):
    host = fqdn(a.name)
    with locked():
        hosts = load(HOSTS, {})
        if host not in hosts:
            die(f'{host} is not published by oopuo')
        del hosts[host]
        save(HOSTS, hosts)
        write_sites(hosts)
        if env_value('CLOUDFLARE_API_TOKEN') and load(STATE, {}).get('tunnel_id'):
            try:
                st = ids()
                sync_ingress(st, hosts)
                drop_dns(st, host)
            except CFError as e:
                die(f'removed locally, Cloudflare cleanup failed: {e}')
    print(f'{host}: removed')
    return 0


def cmd_ls(a):
    hosts = load(HOSTS, {})
    if not hosts:
        print('nothing published')
    for host, e in sorted(hosts.items()):
        where = e['dir'] if e['kind'] == 'static' else e['service']
        flags = ' noindex' if e.get('noindex') else ''
        print(f'https://{host}/  {e["kind"]}: {where}{flags}')
    return 0


def cmd_status(a):
    st, hosts = load(STATE, {}), load(HOSTS, {})
    print(f"token: {'set' if env_value('CLOUDFLARE_API_TOKEN') else 'MISSING'}")
    print(f"tunnel {TUNNEL}: {st.get('tunnel_id', 'not created yet')}  (initialized {st.get('initialized', 'no')})")
    for unit in ('oopuo-static.service', 'oopuo-tunnel.service', 'oopuo-autoinit.path', 'oopuo-autoinit.timer'):
        r = systemctl('is-active', unit, check=False)
        print(f"{unit}: {r.stdout.strip() or 'inactive'}")
    try:
        with urllib.request.urlopen(f'http://{METRICS}/ready', timeout=3) as r:
            print(f"connector: ready, {json.load(r).get('readyConnections')} connections")
    except Exception:
        print('connector: not running')
    if st.get('last_error'):
        print(f"last error: {st['last_error']}")
    for host, e in sorted(hosts.items()):
        print(f"https://{host}/ -> {probe(host) or 'no answer'}  [{e['kind']}: {e.get('dir') or e['service']}]")
    return 0


def cmd_audit(a):
    try:
        st = zone_ids()
        tunnels = {t['id']: t for t in cf_all(f"/accounts/{st['account_id']}/cfd_tunnel", params={'is_deleted': 'false'})}
        records = cf_all(f"/zones/{st['zone_id']}/dns_records")
    except CFError as e:
        die(str(e))
    for t in tunnels.values():
        print(f"tunnel {t['name']}: {t['id']} status={t.get('status')} connections={len(t.get('connections') or [])}")
    for r in sorted(records, key=lambda r: r['name']):
        if r['type'] not in ('A', 'AAAA', 'CNAME'):
            continue
        tid = r['content'][:-len('.cfargotunnel.com')] if r['content'].endswith('.cfargotunnel.com') else None
        via = f" -> tunnel {tunnels[tid]['name']} ({tunnels[tid].get('status')})" if tid in tunnels else (
            ' -> DELETED tunnel' if tid else '')
        print(f"{r['name']}: {r['type']} {r['content']}{' proxied' if r.get('proxied') else ''}{via}")
    return 0


def cmd_sync(a):
    with locked():
        try:
            if not load(STATE, {}).get('initialized'):
                init()
            results, errors = sync()
        except CFError as e:
            die(str(e))
    for k, v in results.items():
        print(f'{k}: {v}')
    if errors:
        die('; '.join(errors))
    return 0


def cmd_init(a):
    with locked():
        try:
            n = init()
            results, errors = sync()
        except CFError as e:
            die(str(e))
    print(f'tunnel {TUNNEL} connected ({n} connections); ' + ', '.join(f'{k}: {v}' for k, v in results.items()))
    if errors:
        die('; '.join(errors))
    return 0


def save_env(name, value):
    """Same contract as Hermes' own .env writer: flock .env.lock, tmp file + fsync + atomic rename, mode 0600."""
    ENV_FILE.parent.mkdir(parents=True, exist_ok=True)
    with open(ENV_FILE.with_name(ENV_FILE.name + '.lock'), 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        lines = ENV_FILE.read_text().splitlines() if ENV_FILE.exists() else []
        lines = [l for l in lines if not re.match(rf'\s*(?:export\s+)?{name}\s*=', l)] + [f'{name}={value}']
        fd, tmp = tempfile.mkstemp(dir=ENV_FILE.parent, prefix='.env_', suffix='.tmp')
        with os.fdopen(fd, 'w') as f:
            f.write('\n'.join(lines) + '\n')
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, ENV_FILE)


def token_report():
    """Check lines for what the current token can do (never shows the token). TokenRejected if Cloudflare refuses it."""
    def try_cf(*args, **kw):
        try:
            return True, cf(*args, **kw) or []
        except TokenRejected:
            raise
        except CFError:
            return False, []
    lines, good = [], True
    _, zones = try_cf('GET', '/zones', params={'name': ZONE})
    if zones:
        z = zones[0]
        accounts = [(z['account']['id'], z['account'].get('name') or z['account']['id'])]
        lines.append(f'✓ sees zone {ZONE} (account: {accounts[0][1]})')
        if try_cf('GET', f'/zones/{z["id"]}/dns_records', params={'per_page': 1})[0]:
            lines.append(f'✓ DNS access on {ZONE}')
        else:
            good = False
            lines.append(f'✗ no DNS access on {ZONE}  -> add  Zone > DNS > Edit  (zone {ZONE})')
    else:
        good = False
        other = sorted(x.get('name', '?') for x in try_cf('GET', '/zones', params={'per_page': 50})[1])
        if other:
            lines.append(f'✗ does not see {ZONE}, only: {", ".join(other[:6])}  -> set Zone Resources to {ZONE} '
                         f'(or {ZONE} lives in another Cloudflare account)')
        else:
            lines.append(f'✗ cannot read zone {ZONE}  -> add  Zone > Zone > Read  (zone {ZONE})')
        accounts = [(x['id'], x.get('name') or x['id']) for x in try_cf('GET', '/accounts', params={'per_page': 50})[1]]
    tunnel = [name for aid, name in accounts if try_cf('GET', f'/accounts/{aid}/cfd_tunnel', params={'per_page': 1})[0]]
    if tunnel:
        lines.append(f'✓ tunnel access (account: {", ".join(tunnel)})')
    else:
        good = False
        where = f' on account {accounts[0][1]}' if zones else ''
        lines.append(f'✗ no tunnel access{where}  -> add  Account > Cloudflare Tunnel > Edit')
    return good, lines


def cmd_check(a):
    if not env_value('CLOUDFLARE_API_TOKEN'):
        die(f'CLOUDFLARE_API_TOKEN is not set (run `oopuo token`)')
    try:
        good, lines = token_report()
    except CFError as e:
        die(str(e))
    print('\n'.join(lines))
    return 0 if good else 1


def cmd_token(a):
    value = getpass.getpass('Cloudflare API token (input hidden): ').strip()
    if not re.fullmatch(r'[A-Za-z0-9_\-]{30,200}', value):
        die('that does not look like a Cloudflare API token')
    os.environ['CLOUDFLARE_API_TOKEN'] = value
    try:
        good, lines = token_report()
    except CFError as e:
        die(f'token not saved: {e}')
    print('\n'.join(lines))
    with locked():
        save_env('CLOUDFLARE_API_TOKEN', value)
    print(f'saved as CLOUDFLARE_API_TOKEN in {ENV_FILE}')
    if not good:
        retry = systemctl('is-active', 'oopuo-autoinit.timer', check=False).stdout.strip() == 'active'
        print('not live yet: add the permission(s) marked ✗ in Cloudflare (My Profile > API Tokens > Edit; the token '
              'value stays the same). ' + ('This server re-checks every 2 minutes and goes live on its own; '
                                           'no need to paste again.' if retry else 'Then run `oopuo init`.'))
        return 0
    return cmd_init(a)


def notify(a, text):
    bot = env_value('TELEGRAM_BOT_TOKEN')
    if not (a.notify_chat and bot):
        return
    body = {'chat_id': a.notify_chat, 'text': text, 'disable_web_page_preview': True}
    if a.notify_thread:
        body['message_thread_id'] = int(a.notify_thread)
    try:
        req = urllib.request.Request(f'https://api.telegram.org/bot{bot}/sendMessage', data=json.dumps(body).encode(),
                                     headers={'Content-Type': 'application/json'})
        urllib.request.urlopen(req, timeout=20).read()
    except Exception as e:
        print(f'notify failed: {type(e).__name__}', file=sys.stderr)   # never print the URL: it holds the bot token


def install_autoinit(a):
    py = '/usr/bin/python3'
    notify_args = f' --notify-chat {a.notify_chat}' if a.notify_chat else ''
    notify_args += f' --notify-thread {a.notify_thread}' if a.notify_thread else ''
    ensure_unit('oopuo-autoinit.service', f"""[Unit]
Description=oopuo: bring the {ZONE} tunnel up once CLOUDFLARE_API_TOKEN exists

[Service]
Type=oneshot
ExecStart={py} {Path(__file__).resolve()} autoinit{notify_args}
""", activate=False)
    ensure_unit('oopuo-autoinit.path', f"""[Unit]
Description=oopuo: watch {ENV_FILE} for CLOUDFLARE_API_TOKEN

[Path]
PathChanged={ENV_FILE}
Unit=oopuo-autoinit.service

[Install]
WantedBy=default.target
""")
    ensure_unit('oopuo-autoinit.timer', f"""[Unit]
Description=oopuo: re-check the {ZONE} tunnel setup every 2 minutes until it is live

[Timer]
OnCalendar=*:0/2
AccuracySec=10s
Unit=oopuo-autoinit.service

[Install]
WantedBy=timers.target
""")
    print('oopuo-autoinit.path + .timer installed: the tunnel comes up as soon as a working token is saved')
    return 0


def cmd_autoinit(a):
    if a.install:
        return install_autoinit(a)
    if not env_value('CLOUDFLARE_API_TOKEN'):
        return 0
    results, errors = {}, []
    with locked():
        st = load(STATE, {})
        if st.get('notified'):
            systemctl('disable', '--now', 'oopuo-autoinit.path', 'oopuo-autoinit.timer', check=False)
            return 0
        if not st.get('initialized'):          # `oopuo token` may have run init already: then just report
            try:
                init()
                results, errors = sync()
            except CFError as e:               # e.g. a permission still missing: the timer retries every 2 min
                msg = str(e)
                st = load(STATE, {})
                seen = st.get('notified_errors', [])
                if msg not in seen and not isinstance(e, CFNetworkError):
                    notify(a, f'⏳ {ZONE} setup is waiting: {msg}. Re-checking every 2 minutes; it goes live on its '
                              f'own once fixed.')
                    st['notified_errors'] = (seen + [msg])[-20:]
                st['last_error'] = msg
                save(STATE, st)
                print(msg, file=sys.stderr)
                return 0
    lines = [f'https://{h}/ ({probe(h, tries=12) or "no answer"})' for h in sorted(load(HOSTS, {}))]
    text = f'✅ Live: {", ".join(lines) or "no hosts yet"}. Tunnel {TUNNEL} is up; any new <name>.{ZONE} is now one command.'
    if errors:
        text += ' Problems: ' + '; '.join(errors)
    notify(a, text)
    print(text)
    with locked():
        st = load(STATE, {})
        st['notified'] = now()
        st.pop('notified_errors', None)
        save(STATE, st)
    systemctl('disable', '--now', 'oopuo-autoinit.path', 'oopuo-autoinit.timer', check=False)
    return 0


def main():
    ap = argparse.ArgumentParser(prog='oopuo', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest='cmd', required=True)
    p = sub.add_parser('add', help='publish a folder or local service at <name>.' + ZONE)
    p.add_argument('name')
    p.add_argument('--dir')
    p.add_argument('--port', type=int)
    p.add_argument('--url')
    p.add_argument('--noindex', action='store_true', help='static: send X-Robots-Tag noindex (previews)')
    p.add_argument('--headers-from', help='static: take `Header always set` lines from this .htaccess')
    p.add_argument('--replace', action='store_true', help='take over a name whose DNS points elsewhere')
    p.add_argument('--allow-sensitive', action='store_true', help='allow an internal port (needs nano OK)')
    p.set_defaults(fn=cmd_add)
    p = sub.add_parser('rm', help='unpublish <name>')
    p.add_argument('name')
    p.set_defaults(fn=cmd_rm)
    for name, fn, text in (('ls', cmd_ls, 'list published hosts'), ('status', cmd_status, 'health of everything'),
                           ('audit', cmd_audit, 'all tunnels + DNS records of the zone'),
                           ('sync', cmd_sync, 'make Cloudflare match hosts.json'),
                           ('init', cmd_init, 'create/connect the tunnel, then sync'),
                           ('token', cmd_token, 'save CLOUDFLARE_API_TOKEN from a hidden prompt, then init'),
                           ('check', cmd_check, 'show which permissions the saved token has')):
        sub.add_parser(name, help=text).set_defaults(fn=fn)
    p = sub.add_parser('autoinit', help='(systemd) init once the token appears')
    p.add_argument('--install', action='store_true')
    p.add_argument('--notify-chat')
    p.add_argument('--notify-thread')
    p.set_defaults(fn=cmd_autoinit)
    a = ap.parse_args()
    sys.exit(a.fn(a) or 0)


if __name__ == '__main__':
    main()
