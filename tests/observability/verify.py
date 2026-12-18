"""Run over kubectl exec in the tokenless synthetic container. Read-only checks."""
import json
import re
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen


def get(port, path, **params):
    url = f'http://127.0.0.1:{port}' + path
    if params:
        url += '?' + urlencode(params)
    try:
        with urlopen(url, timeout=5) as result:
            return json.load(result)
    except HTTPError as exc:
        raise RuntimeError(f'{port}{path} returned HTTP {exc.code}') from exc


def query(expr):
    return get(9090, '/api/v1/query', query=expr)['data']['result']


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def verify():
    require(get(3000, '/api/dashboards/uid/lab-sre')['dashboard']['uid'] == 'lab-sre', 'Missing Grafana dashboard')
    require({'prom', 'logs', 'traces'} <= {d['uid'] for d in get(3000, '/api/datasources')}, 'Missing data sources')
    for uid in ('prom', 'logs', 'traces'):
        health = get(3000, '/api/datasources/uid/' + uid + '/health')
        require(health['status'].lower() == 'ok', f"Grafana health failed for {uid}")
    require(len(query('up == 1')) == 7, 'Missing scrape target')
    require(query('lab_probe_success == 1') and query('lab:budget_remaining:ratio24h'), 'Missing probe or budget')
    require(query('time() - lab_notification_timestamp_seconds{alert="Watchdog",state="firing"} < 360'),
            'No recent watchdog webhook')
    expected = {'team-a', 'team-a-research', 'team-b', 'platform-tools'}
    for expr in ['lab_quota_read_ok == 1', 'lab_requested_cpu_cores{kind="used"}', 'lab_requested_memory_bytes{kind="hard"}']:
        require({v['metric']['namespace'] for v in query(expr)} == expected, 'Missing quota data for ' + expr)
    streams = get(3100, '/loki/api/v1/query_range', query='{service_name="lab-synthetic"} |= "hello ok"', limit=8)
    for item in streams['data']['result']:
        trace = re.search('trace_id=([a-f0-9]{32})', item['values'][0][1])[1]
        batches = get(3200, '/api/traces/' + trace)['batches']
        spans = {s['kind']: s for b in batches for group in b['scopeSpans'] for s in group['spans']}
        if set(spans) == {'SPAN_KIND_CLIENT', 'SPAN_KIND_SERVER'}:
            if spans['SPAN_KIND_SERVER']['parentSpanId'] == spans['SPAN_KIND_CLIENT']['spanId']:
                print('Verified dashboard, 3 data source health checks, 7 scrapes, SLO, watchdog, 4 quotas and linked Loki/Tempo spans', trace)
                return
    raise RuntimeError('No matching synthetic log and complete trace')


for attempt in range(24):
    try:
        verify()
        break
    except Exception as exc:
        print('Waiting for telemetry:', exc, flush=True)
        if attempt == 23:
            raise
        time.sleep(5)
