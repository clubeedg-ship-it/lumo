#!/usr/bin/env python3
"""Host-routed static file server for oopuo: one process serves every static <name>.oopuo.nl site.

  oopuo_static.py --sites ~/srv/oopuo/sites.json [--listen 127.0.0.1:8796]

sites.json (written by `oopuo add --dir`, re-read automatically when it changes):
  {"edge.oopuo.nl": {"dir": "/abs/dist", "noindex": true, "headers_from": "/abs/.htaccess"}}

Loopback only: the oopuo-web cloudflared connector is the only client. Behaviour:
directory -> index.html (with trailing-slash redirect), the site's 404.html for unknown paths, no directory
listings, dotfiles hidden (except .well-known), symlinks may not leave the site root, single Range requests
(video seeking), ETag/Last-Modified revalidation, gzip for text, long cache only for hashed asset folders.
Extra response headers per site: `Header always set[ifempty] Name "value"` lines of `headers_from`
(e.g. the production .htaccess), plus X-Robots-Tag: noindex when `noindex` is true.
"""
import argparse, gzip, json, mimetypes, os, re, sys, threading, urllib.parse
from email.utils import formatdate, parsedate_to_datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ap = argparse.ArgumentParser()
ap.add_argument('--sites', required=True)
ap.add_argument('--listen', default='127.0.0.1:8796')
args = ap.parse_args()

for ext, typ in (('.avif', 'image/avif'), ('.webp', 'image/webp'), ('.webm', 'video/webm'), ('.woff2', 'font/woff2'),
                 ('.mjs', 'text/javascript'), ('.webmanifest', 'application/manifest+json'), ('.wasm', 'application/wasm'),
                 ('.glb', 'model/gltf-binary'), ('.gltf', 'model/gltf+json'), ('.md', 'text/markdown')):
    mimetypes.add_type(typ, ext)

BASE_HEADERS = {'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'strict-origin-when-cross-origin'}
TEXTY = re.compile(r'^(text/|application/(javascript|json|xml|ld\+json|manifest\+json)|image/svg\+xml)')
HASHED = re.compile(r'/(_astro|assets|_next/static|static/(js|css|media))/')
_lock = threading.Lock()
_state = {'mtime': None, 'sites': {}}
_gz_cache = {}   # (path, mtime_ns, size) -> gzipped bytes (text files < 2 MB)


def header_lines(path):
    out = {}
    try:
        with open(path, encoding='utf-8', errors='ignore') as f:
            for line in f:
                m = re.match(r'\s*Header\s+always\s+set(?:ifempty)?\s+(\S+)\s+"(.*)"\s*$', line)
                if m:
                    out[m.group(1)] = m.group(2)
    except OSError:
        pass
    return out


def sites():
    try:
        mtime = os.stat(args.sites).st_mtime_ns
    except FileNotFoundError:
        return {}
    with _lock:
        if mtime != _state['mtime']:
            try:
                with open(args.sites) as f:
                    raw = json.load(f)
                table = {}
                for host, conf in raw.items():
                    headers = dict(BASE_HEADERS)
                    if conf.get('headers_from'):
                        headers.update(header_lines(conf['headers_from']))
                    if conf.get('noindex'):
                        headers['X-Robots-Tag'] = 'noindex, nofollow'
                    table[host.lower().rstrip('.')] = {'root': os.path.realpath(conf['dir']), 'headers': headers}
                _state.update(mtime=mtime, sites=table)
            except (OSError, ValueError, KeyError, AttributeError) as e:
                print(f'oopuo_static: keeping previous sites table, cannot read {args.sites}: {e}', file=sys.stderr)
        return _state['sites']


class Handler(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'
    server_version = 'oopuo'
    sys_version = ''
    timeout = 60

    def log_message(self, *a):
        pass

    def respond(self, code, body=b'', ctype='text/plain; charset=utf-8', extra=None, site=None, length=None):
        self.send_response(code)
        headers = dict(site['headers'] if site else BASE_HEADERS)
        headers.update(extra or {})
        if code != 304:   # a 304 carries no body; a Content-Length of 0 could overwrite cached metadata
            self.send_header('Content-Type', ctype)
            self.send_header('Content-Length', str(len(body) if length is None else length))
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        if self.command != 'HEAD' and body:
            self.wfile.write(body)

    def refuse(self):
        self.close_connection = True   # a request body may still be unread
        self.respond(405, b'Method not allowed\n', extra={'Allow': 'GET, HEAD', 'Connection': 'close'})

    do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = refuse

    def do_HEAD(self):
        self.do_GET()

    def do_GET(self):
        host = (self.headers.get('Host') or '').split(':')[0].lower().rstrip('.')
        site = sites().get(host)
        if not site:
            return self.respond(404, b'Unknown site\n')
        parts = urllib.parse.urlsplit(self.path)
        path = urllib.parse.unquote(parts.path)
        segs = [s for s in path.split('/') if s]
        if '\x00' in path or any(s.startswith('.') and s != '.well-known' for s in segs):
            return self.not_found(site)
        root = site['root']
        fs = os.path.realpath(os.path.join(root, *segs))
        if fs != root and not fs.startswith(root + os.sep):
            return self.not_found(site)
        if os.path.isdir(fs):
            if not parts.path.endswith('/'):
                loc = parts.path + '/' + (f'?{parts.query}' if parts.query else '')
                return self.respond(301, extra={'Location': loc}, site=site)
            fs = os.path.join(fs, 'index.html')
        if not os.path.isfile(fs):
            return self.not_found(site)
        self.send_file(site, fs, path)

    def not_found(self, site):
        page = os.path.join(site['root'], '404.html')
        if os.path.isfile(page):
            with open(page, 'rb') as f:
                return self.respond(404, f.read(), 'text/html; charset=utf-8', {'Cache-Control': 'no-cache'}, site)
        self.respond(404, b'Not found\n', site=site)

    def send_file(self, site, fs, path, code=200):
        st = os.stat(fs)
        ctype = mimetypes.guess_type(fs)[0] or 'application/octet-stream'
        texty = bool(TEXTY.match(ctype))
        if texty and 'charset' not in ctype:
            ctype += '; charset=utf-8'
        etag = f'"{st.st_size:x}-{st.st_mtime_ns:x}"'
        if HASHED.search(path):
            cache = 'public, max-age=31536000, immutable'
        elif ctype.startswith('text/html'):
            cache = 'no-cache'
        else:
            cache = 'public, max-age=3600'
        extra = {'Cache-Control': cache, 'ETag': etag, 'Last-Modified': formatdate(st.st_mtime, usegmt=True),
                 'Accept-Ranges': 'bytes'}
        if self.not_modified(etag, st.st_mtime):
            return self.respond(304, extra=extra, site=site, length=0)
        size = st.st_size
        rng = self.headers.get('Range')
        m = re.fullmatch(r'bytes=(\d*)-(\d*)', (rng or '').strip())
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start, end = int(m.group(1)), (int(m.group(2)) if m.group(2) else size - 1)
            else:
                start, end = max(0, size - int(m.group(2))), size - 1
            end = min(end, size - 1)
            if start >= size or start > end:
                return self.respond(416, extra={'Content-Range': f'bytes */{size}'}, site=site)
            extra['Content-Range'] = f'bytes {start}-{end}/{size}'
            return self.stream(206, site, fs, ctype, extra, start, end - start + 1)
        if texty and size < 2_000_000 and 'gzip' in (self.headers.get('Accept-Encoding') or ''):
            key = (fs, st.st_mtime_ns, size)
            body = _gz_cache.get(key)
            if body is None:
                with open(fs, 'rb') as f:
                    body = gzip.compress(f.read(), 6)
                if len(_gz_cache) > 512:
                    _gz_cache.clear()
                _gz_cache[key] = body
            extra.update({'Content-Encoding': 'gzip', 'Vary': 'Accept-Encoding'})
            return self.respond(code, body, ctype, extra, site)
        if texty:
            extra['Vary'] = 'Accept-Encoding'
        self.stream(code, site, fs, ctype, extra, 0, size)

    def not_modified(self, etag, mtime):
        inm = self.headers.get('If-None-Match')
        if inm:
            return etag in [t.strip().removeprefix('W/') for t in inm.split(',')] or inm.strip() == '*'
        ims = self.headers.get('If-Modified-Since')
        if ims:
            try:
                return int(mtime) <= parsedate_to_datetime(ims).timestamp()
            except (TypeError, ValueError):
                return False
        return False

    def stream(self, code, site, fs, ctype, extra, start, length):
        self.respond(code, ctype=ctype, extra=extra, site=site, length=length)
        if self.command == 'HEAD':
            return
        try:
            with open(fs, 'rb') as f:
                f.seek(start)
                left = length
                while left > 0:
                    chunk = f.read(min(262144, left))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    left -= len(chunk)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True


if __name__ == '__main__':
    host, port = args.listen.rsplit(':', 1)
    print(f'oopuo_static: serving {args.sites} on {host}:{port}', file=sys.stderr)
    Server((host, int(port)), Handler).serve_forever()
