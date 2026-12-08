from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from contextlib import closing
from urllib.parse import urlsplit, parse_qs
import argparse
import json
import re
import sqlite3
import webbrowser

ROOT = Path(__file__).resolve().parent
PAGE = (ROOT / 'index.html').read_bytes()
DB = ROOT / 'wishes.sqlite3'
LIMIT = 24

def connect():
    db = sqlite3.connect(DB, timeout=5)
    db.row_factory = sqlite3.Row
    return db

with closing(connect()) as db, db:
    db.execute('PRAGMA journal_mode=WAL')
    db.execute('CREATE TABLE IF NOT EXISTS wishes (id INTEGER PRIMARY KEY, request_id TEXT UNIQUE NOT NULL, message TEXT NOT NULL CHECK(length(message) BETWEEN 1 AND 280))')

class Mailbox(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, code, payload, content_type='application/json; charset=utf-8'):
        body = payload if isinstance(payload, bytes) else json.dumps(payload, ensure_ascii=False).encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Referrer-Policy', 'no-referrer')
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        target = urlsplit(self.path)
        if target.path in ('/', '/index.html'):
            self.reply(200, PAGE, 'text/html; charset=utf-8')
            return
        if target.path != '/api/wishes':
            self.reply(404, {'error': '没有找到这个页面。'})
            return
        try:
            before = int(parse_qs(target.query).get('before', [str(2**63-1)])[0])
            if not 0 < before <= 2**63-1:
                raise ValueError()
        except ValueError:
            self.reply(400, {'error': '这页来信的编号无效。'})
            return
        with closing(connect()) as db:
            rows = db.execute('SELECT id, message FROM wishes WHERE id < ? ORDER BY id DESC LIMIT ?', (before, LIMIT+1)).fetchall()
        items = [{'message': row['message']} for row in rows[:LIMIT]]
        self.reply(200, {'items': items, 'next': rows[LIMIT-1]['id'] if len(rows)>LIMIT else None})

    def do_POST(self):
        if urlsplit(self.path).path != '/api/wishes':
            self.reply(404, {'error': '没有找到这个信箱。'})
            return
        origin = self.headers.get('Origin')
        host = self.headers.get('Host')
        if origin and origin not in (f'http://{host}', f'https://{host}'):
            self.reply(403, {'error': '请从信箱所在的网页投递。'})
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 4096 or self.headers.get_content_type() != 'application/json':
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            message = data['message'].strip()
            request_id = data['requestId']
            if not 1 <= len(message) <= 280 or not re.fullmatch(r'[A-Za-z0-9_-]{10,80}',request_id):
                raise ValueError()
        except (ValueError, AttributeError, KeyError, TypeError):
            self.reply(400, {'error': '请写 1 到 280 个字再投递。'})
            return
        try:
            with closing(connect()) as db, db:
                db.execute('INSERT INTO wishes(request_id,message) VALUES (?,?) ON CONFLICT(request_id) DO NOTHING',(request_id,message))
        except sqlite3.Error:
            self.reply(503, {'error': '信箱正忙，请稍后重试。'})
            return
        self.reply(201, {'ok': True})

if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--host', default='0.0.0.0')
    parser.add_argument('--port', type=int, default=8765)
    parser.add_argument('--open', action='store_true')
    args = parser.parse_args()
    with ThreadingHTTPServer((args.host,args.port),Mailbox) as server:
        print(f'信箱已打开：http://localhost:{args.port}',flush=True)
        if args.open:
            webbrowser.open(f'http://localhost:{args.port}')
        server.serve_forever()

