"""Two small lab processes. Emit only bounded synthetic data, never response bodies."""
from decimal import Decimal
from http.client import HTTPConnection, HTTPSConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Queue, Full
import re
import secrets
import ssl
from threading import Thread
import time

TOKEN_DIR = Path('/var/run/secrets/kubernetes.io/serviceaccount')
OUTBOX = Queue(32)
NOTIFICATIONS = {}
TEAMS = json.loads(os.environ.get('TEAMS', '{}'))


def request(conn, method, path, body=None, headers=None):
    try:
        conn.request(method, path, body, headers or {})
        response = conn.getresponse()
        if response.status != 200:
            raise ValueError('Unexpected HTTP status')
        return response.read(32768)
    finally:
        conn.close()


def export():
    while True:
        signal, payload = OUTBOX.get()
        try:
            request(HTTPConnection('telemetry' if TEAMS else '127.0.0.1', 4318, timeout=2), 'POST', '/v1/' + signal,
                    json.dumps(payload), {'Content-Type': 'application/json'})
        except Exception as exc:
            print('OTLP export failed', signal, type(exc).__name__, flush=True)


def emit(service, trace, span, parent, start, ok):
    resource = {'attributes': [{'key': 'service.name', 'value': {'stringValue': service}}]}
    now = str(time.time_ns())
    ids = {'traceId': trace, 'spanId': span}
    event = {**ids, 'name': 'GET hello' if parent else 'GET /check', 'kind': 2 if parent else 3,
             'startTimeUnixNano': str(start), 'endTimeUnixNano': now, 'status': {'code': 1 if ok else 2}}
    if parent:
        event['parentSpanId'] = parent
    message = 'hello ' + ('ok' if ok else 'failed') + ' trace_id=' + trace
    log = {**ids, 'timeUnixNano': now, 'body': {'stringValue': message}, 'severityText': 'INFO' if ok else 'ERROR'}
    try:
        OUTBOX.put_nowait(('traces', {'resourceSpans': [{'resource': resource, 'scopeSpans': [{'spans': [event]}]}]}))
        OUTBOX.put_nowait(('logs', {'resourceLogs': [{'resource': resource, 'scopeLogs': [{'logRecords': [log]}]}]}))
    except Full:
        print('Dropping synthetic telemetry, queue full', flush=True)


def probe(trace, span, parent=None):
    start = time.time_ns()
    try:
        if parent:
            body = request(HTTPConnection('hello.hello.svc.cluster.local', timeout=2), 'GET', '/')
            ok = body.strip() == b'Hello from platform-lab!'
        else:
            body = request(HTTPConnection('observer', 8080, timeout=4), 'GET', '/check',
                           headers={'traceparent': f'00-{trace}-{span}-01'})
            ok = body == b'ok'
    except Exception:
        ok = False
    duration = (time.time_ns() - start) / 1e9
    emit('lab-gateway' if parent else 'lab-synthetic', trace, span, parent, start, ok)
    return ok, duration


def quantity(value):
    match = re.fullmatch(r'(\d+(?:\.\d+)?)([numkKMGTPE]i?)?', value)
    if not match:
        raise ValueError('Unknown resource quantity')
    number, unit = match.groups()
    factor = {'n': 1e-9, 'u': 1e-6, 'm': 1e-3, None: 1}.get(unit)
    if factor is None:
        factor = (1024 if unit.endswith('i') else 1000) ** ('KMGTPE'.index(unit[0].upper()) + 1)
    return float(Decimal(number) * Decimal(str(factor)))


def quotas():
    for ns, team in TEAMS.items():
        labels = f'namespace="{ns}",team="{team}"'
        try:
            conn = HTTPSConnection('kubernetes.default.svc', timeout=1, context=ssl.create_default_context(
                cafile=str(TOKEN_DIR / 'ca.crt')))
            raw = request(conn, 'GET', f'/api/v1/namespaces/{ns}/resourcequotas/team-quota',
                          headers={'Authorization': 'Bearer ' + (TOKEN_DIR / 'token').read_text().strip()})
            status = json.loads(raw)['status']
            metrics = []
            for kind in ['used', 'hard']:
                for resource, unit in [('cpu', 'cores'), ('memory', 'bytes')]:
                    value = quantity(status[kind]['requests.' + resource])
                    metrics.append(f'lab_requested_{resource}_{unit}{{{labels},kind="{kind}"}} {value}')
            yield from metrics
            yield f'lab_quota_read_ok{{{labels}}} 1'
        except Exception as exc:
            print('Quota read failed', ns, type(exc).__name__, flush=True)
            yield f'lab_quota_read_ok{{{labels}}} 0'


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, body, status=200):
        self.send_response(status)
        self.send_header('Content-Type', 'text/plain; version=0.0.4; charset=utf-8')
        self.end_headers()
        self.wfile.write(body.encode())

    def do_GET(self):
        if self.path == '/health':
            return self.reply('ok')
        if TEAMS and self.path == '/check':
            match = re.fullmatch('00-([a-f0-9]{32})-([a-f0-9]{16})-01', self.headers.get('traceparent', ''))
            if not match:
                return self.reply('invalid trace', 400)
            ok, _ = probe(match[1], secrets.token_hex(8), match[2])
            return self.reply('ok' if ok else 'failed', 200 if ok else 503)
        if self.path != '/metrics':
            return self.reply('missing', 404)
        if TEAMS:
            return self.reply('\n'.join(quotas()) + '\n')
        ok, duration = probe(secrets.token_hex(16), secrets.token_hex(8))
        rows = [f'lab_probe_success {int(ok)}', f'lab_probe_duration_seconds {duration:.6f}',
                f'lab_probe_timestamp_seconds {int(time.time())}']
        # The opt-in local collector writes this file atomically. Export no raw labels.
        try:
            snapshot = json.loads(Path('/tmp/security.json').read_text())
            for key in ('timestamp', 'shells', 'execs', 'unmanaged', 'drops', 'drill'):
                rows.append(f'lab_runtime_{key} {int(snapshot[key])}')
        except (OSError, ValueError, KeyError, TypeError):
            pass
        for (name, state), stamp in list(NOTIFICATIONS.items()):
            rows.append(f'lab_notification_timestamp_seconds{{alert="{name}",state="{state}"}} {stamp}')
        self.reply('\n'.join(rows) + '\n')

    def do_POST(self):
        if TEAMS or self.path != '/alerts':
            return self.reply('missing', 404)
        size = int(self.headers.get('Content-Length', '0'))
        if not 0 < size <= 65536:
            return self.reply('invalid size', 400)
        for alert in json.loads(self.rfile.read(size))['alerts']:
            name, state = alert['labels']['alertname'], alert['status']
            if name in ('Watchdog', 'RuntimeFinding', 'RuntimeCollectorStale', 'MonitoringGap', 'HelloUnavailable', 'FastBudgetBurn') and state in ('firing', 'resolved'):
                NOTIFICATIONS[name, state] = int(time.time())
                print('Local alert', name, state, flush=True)
        self.reply('ok')


if __name__ == '__main__':
    Thread(target=export, daemon=True).start()
    ThreadingHTTPServer(('0.0.0.0', 8080) if TEAMS else ('127.0.0.1', 8000), Handler).serve_forever()
