#!/usr/bin/env python3
"""Standalone loopback-only Release Studio. Never imports the CCI server."""
import argparse
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import secrets
import subprocess
import sys
import threading
import webbrowser

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
TOKEN=secrets.token_urlsafe(32)
WORKERS=threading.BoundedSemaphore(2)

class Handler(SimpleHTTPRequestHandler):
    def __init__(self,*args,**kwargs):super().__init__(*args,directory=str(HERE),**kwargs)
    def local_host(self):
        return self.headers.get('Host')==f'127.0.0.1:{self.server.server_port}'
    def end_headers(self):
        self.send_header('Cache-Control','no-store')
        self.send_header('X-Content-Type-Options','nosniff')
        super().end_headers()
    def do_GET(self):
        if not self.local_host():self.send_error(403);return
        if self.path in ('/','/index.html'):
            text=(HERE/'index.html').read_text().replace('</head>',f'<script>window.STUDIO_NATIVE_TOKEN={json.dumps(TOKEN)};</script></head>')
            body=text.encode();self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body);return
        name=self.path.split('?',1)[0]
        if name not in {'/studio.js','/studio.css','/catalog.js','/templates.js','/native.js'}:
            self.send_error(404);return
        super().do_GET()
    def do_POST(self):
        if self.path!='/api/native':self.send_error(404);return
        origin=f'http://127.0.0.1:{self.server.server_port}'
        if not self.local_host() or self.headers.get('Origin')!=origin or self.headers.get('X-Studio-Token')!=TOKEN:
            self.send_error(403);return
        try:
            length=int(self.headers.get('Content-Length','0'))
            if not 0<length<=20*1024*1024:raise ValueError('Request too large or empty.')
            if self.headers.get('Content-Type')!='application/json':raise ValueError('Expected JSON.')
            payload=json.loads(self.rfile.read(length))
            if not isinstance(payload,dict):raise ValueError('Expected a request object.')
            if not WORKERS.acquire(blocking=False):raise ValueError('Preview is busy. Try again shortly.')
            try:
                process=subprocess.run([sys.executable,str(HERE/'native_worker.py')],input=json.dumps(payload),capture_output=True,text=True,cwd=ROOT,timeout=90)
            finally:WORKERS.release()
            result=json.loads(process.stdout)
            status=422 if 'error' in result else 200
        except subprocess.TimeoutExpired:
            result={'error':'Rendering exceeded 90 seconds. Try a smaller release.'};status=422
        except Exception as exc:
            result={'error':str(exc)[:300]};status=400
        body=json.dumps(result).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    def log_message(self,*args):pass


def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--port',type=int,default=8931);parser.add_argument('--no-open',action='store_true');args=parser.parse_args()
    server=ThreadingHTTPServer(('127.0.0.1',args.port),Handler)
    address=f'http://127.0.0.1:{server.server_port}/'
    print('Release Studio: '+address,flush=True)
    print('Local only. Close this terminal or press Ctrl+C to stop.',flush=True)
    if not args.no_open:webbrowser.open(address)
    try:server.serve_forever()
    except KeyboardInterrupt:pass
    finally:server.server_close()

if __name__=='__main__':main()
