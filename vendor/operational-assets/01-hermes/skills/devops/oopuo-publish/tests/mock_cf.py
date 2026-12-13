#!/usr/bin/env python3
"""Minimal Cloudflare API v4 mock for oopuo tests (zones, cfd_tunnel, configurations, token, dns_records).
Deliberately IGNORES the dns_records `content` filter so the client-side safety checks get exercised."""
import json, re, sys, urllib.parse, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = 'testtoken_abcdefghijklmnopqrstuvwxyz0123'
S = {
    'no_tunnel_perm': False,
    'zones': [{'id': 'Z1', 'name': 'oopuo.nl', 'account': {'id': 'A1', 'name': 'nano'}}],
    'tunnels': {'dead-0000': {'id': 'dead-0000', 'name': 'happy-tenant', 'status': 'down', 'config_src': 'cloudflare',
                              'connections': [], 'deleted_at': None}},
    'configs': {}, 'puts': 0, 'mutations': [],
    'dns': {
        'r1': {'id': 'r1', 'type': 'CNAME', 'name': 'edge.oopuo.nl', 'content': 'dead-0000.cfargotunnel.com', 'proxied': True},
        'r2': {'id': 'r2', 'type': 'CNAME', 'name': 'oopuo.nl', 'content': 'dead-0000.cfargotunnel.com', 'proxied': True},
        'r3': {'id': 'r3', 'type': 'A', 'name': 'mail.oopuo.nl', 'content': '1.2.3.4', 'proxied': False},
        'r4': {'id': 'r4', 'type': 'A', 'name': 'taken.oopuo.nl', 'content': '5.6.7.8', 'proxied': True},
        'r5': {'id': 'r5', 'type': 'AAAA', 'name': 'taken.oopuo.nl', 'content': '::1', 'proxied': True},
        'r6': {'id': 'r6', 'type': 'CNAME', 'name': 'other.oopuo.nl', 'content': 'elsewhere.example.com', 'proxied': True},
    },
}


def ok(result, info=None):
    out = {'success': True, 'errors': [], 'messages': [], 'result': result}
    if info is not None:
        out['result_info'] = info
    return 200, out


def err(code, cf_code, msg):
    return code, {'success': False, 'errors': [{'code': cf_code, 'message': msg}], 'messages': [], 'result': None}


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def handle_any(self):
        u = urllib.parse.urlsplit(self.path)
        q = dict(urllib.parse.parse_qsl(u.query))
        n = int(self.headers.get('Content-Length') or 0)
        body = json.loads(self.rfile.read(n)) if n else None
        p, m = u.path, self.command
        if p == '/__state':
            return self.send(200, S)
        if p == '/__toggle':
            key = {'tunnel': 'no_tunnel_perm', 'zone_read': 'no_zone_read'}[q.get('what', 'tunnel')]
            S[key] = not S.get(key, False)
            return self.send(200, {key: S[key]})
        if p == '/__seed':
            S['dns'][body['id']] = body
            return self.send(200, {'ok': True})
        if self.headers.get('Authorization') != f'Bearer {TOKEN}':
            return self.send(*err(403, 9109, 'Invalid access token'))
        p = p.removeprefix('/client/v4')
        if '/cfd_tunnel' in p:
            if S['no_tunnel_perm']:
                return self.send(*err(403, 10000, 'Authentication error'))
        if m != 'GET':
            S['mutations'].append(f'{m} {p}')
        if p == '/accounts' and m == 'GET':
            return self.send(*ok([{'id': 'A1', 'name': 'nano'}]))
        if p == '/zones' and m == 'GET':
            if S.get('no_zone_read'):          # real API: valid token without Zone Read -> empty list
                return self.send(*ok([]))
            return self.send(*ok([z for z in S['zones'] if q.get('name') in (None, z['name'])]))
        if p == '/accounts/A1/cfd_tunnel':
            if m == 'GET':
                ts = [t for t in S['tunnels'].values() if q.get('name') in (None, t['name'])]
                return self.send(*ok(ts, {'page': 1, 'per_page': 100, 'total_pages': 1, 'count': len(ts)}))
            if m == 'POST':
                assert body['config_src'] == 'cloudflare', body
                t = {'id': str(uuid.uuid4()), 'name': body['name'], 'status': 'inactive', 'config_src': 'cloudflare',
                     'connections': [], 'deleted_at': None}
                S['tunnels'][t['id']] = t
                return self.send(*ok(t))
        mt = re.fullmatch(r'/accounts/A1/cfd_tunnel/([^/]+)/(token|configurations)', p)
        if mt:
            tid, what = mt.groups()
            if tid not in S['tunnels']:
                return self.send(*err(404, 1003, 'tunnel not found'))
            if what == 'token':
                return self.send(*ok(f'eyJmock-{tid}'))
            if m == 'GET':
                return self.send(*ok({'tunnel_id': tid, 'version': S['puts'], 'config': S['configs'].get(tid), 'source': 'cloudflare'}))
            if m == 'PUT':
                cfg = body['config']
                for rule in cfg['ingress']:
                    rule.setdefault('originRequest', {})   # the real API echoes empty originRequest objects
                S['configs'][tid] = cfg
                S['puts'] += 1
                return self.send(*ok({'tunnel_id': tid, 'version': S['puts'], 'config': cfg}))
        if p == '/zones/Z1/dns_records':
            if m == 'GET':
                rs = [r for r in S['dns'].values() if q.get('name') in (None, r['name']) and q.get('type') in (None, r['type'])]
                return self.send(*ok(rs, {'page': 1, 'per_page': 100, 'total_pages': 1, 'count': len(rs)}))
            if m == 'POST':
                if any(r['name'] == body['name'] and r['type'] in ('A', 'AAAA', 'CNAME') for r in S['dns'].values()):
                    return self.send(*err(400, 81053, 'An A, AAAA, or CNAME record with that host already exists.'))
                rid = 'n' + uuid.uuid4().hex[:6]
                S['dns'][rid] = {**body, 'id': rid}
                return self.send(*ok(S['dns'][rid]))
        md = re.fullmatch(r'/zones/Z1/dns_records/([^/]+)', p)
        if md:
            rid = md.group(1)
            if rid not in S['dns']:
                return self.send(*err(404, 81044, 'Record does not exist.'))
            if m == 'PATCH':
                S['dns'][rid].update(body)
                return self.send(*ok(S['dns'][rid]))
            if m == 'DELETE':
                del S['dns'][rid]
                return self.send(*ok({'id': rid}))
        return self.send(*err(404, 7003, f'no route {m} {p}'))

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

    def send(self, code, obj):
        data = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)


ThreadingHTTPServer(('127.0.0.1', int(sys.argv[1])), H).serve_forever()
