#!/usr/bin/env python3
"""Fixed loopback fixture server; starts only when its explicit CLI is invoked.

No product import, directory serving, uploads, mutation route or dependency setup.
The separate approved supervisor owns this process and its execution deadline.
"""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
import os
from pathlib import Path

BUNDLE_SHA256 = '42f8329d989b6f6539dd2b15bbdf0d82025762ac112fbb60dc57b27d7bcf3946'
MODE = 'statistic-same-max-reentry-diagnostic'
BLANK = b'''<!doctype html><html><head><meta charset="utf-8">
<title>Owned same-max reentry diagnostic</title><style>
html,body { margin:0; padding:0; background:white; overflow:hidden; }
#outside { position:absolute; left:0; top:0; width:32px; height:32px; }
#chart { position:absolute; left:2px; top:39px; width:1316px; height:848px; }
</style></head><body><div id="outside" data-role="owned-outside"></div>
<div id="chart" data-role="owned-chart"></div>
<script src="/static/js/echarts.min.js"></script></body></html>'''


def load_bundle(path, expected):
    path = Path(path)
    if not path.is_absolute() or path.resolve() != path or not path.is_file():
        raise RuntimeError('Bundle must be an existing physical absolute file')
    data = path.read_bytes()
    if expected != BUNDLE_SHA256 or hashlib.sha256(data).hexdigest() != expected:
        raise RuntimeError('Only the approved ECharts/ZRender 5.5.0 bytes are allowed')
    return data


def response_for(path, bundle, pid):
    """Pure request mapping, suitable for offline tests without opening a port."""
    if path in ('/', '/blank'):
        return 200, 'text/html; charset=utf-8', BLANK
    if path == '/static/js/echarts.min.js':
        return 200, 'text/javascript; charset=utf-8', bundle
    if path == '/__metric_benchmark_health':
        return 200, 'application/json', json.dumps({'pid': pid, 'mode': MODE}).encode()
    return 404, 'text/plain', b'Not found\n'


def handler_for(bundle):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.0'

        def do_GET(self):
            status, content_type, body = response_for(self.path, bundle, os.getpid())
            self.send_response(status)
            self.send_header('Content-Type', content_type)
            self.send_header('Content-Length', str(len(body)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, fmt, *args):
            # A fixed small log line; no unbounded client-controlled request text.
            print('fixture-http-request', flush=True)

    return Handler


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--port', type=int, choices=(18180,), required=True)
    parser.add_argument('--bundle', type=Path, required=True)
    parser.add_argument('--bundle-sha256', required=True)
    args = parser.parse_args(argv)
    bundle = load_bundle(args.bundle, args.bundle_sha256)
    with HTTPServer(('127.0.0.1', args.port), handler_for(bundle)) as server:
        server.serve_forever(poll_interval=.25)


if __name__ == '__main__':
    main()
