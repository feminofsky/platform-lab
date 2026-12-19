"""Read bounded telemetry over a temporary workload-cluster loopback tunnel.

Never publish global runtime findings to the team catalog. No credentials,
logs, arbitrary PromQL or raw metric labels leave the operator host.
"""
from contextlib import contextmanager
from pathlib import Path
import json
import math
import re
import subprocess
import tempfile
import time
from urllib.parse import urlencode
from urllib.request import build_opener, ProxyHandler

from management_status import WORKLOAD

UNAVAILABLE = 'unavailable'
SCOPE = 'namespace="team-a",team="team-a"'
HTTP = build_opener(ProxyHandler({}))


def fresh(metric, selectors='', seconds=45):
    series = metric + ('{' + selectors + '}' if selectors else '')
    return f'({series} and (time() - timestamp({series}) < {seconds}))'


QUOTA_OK = fresh('lab_quota_read_ok', SCOPE)
QUOTAS = {
    'CPU': 'lab_requested_cpu_cores',
    'memory': 'lab_requested_memory_bytes',
}


@contextmanager
def tunnel():
    # Existing trusted operator access only. No new Service or cross-cluster token.
    command = [*(arg for arg in WORKLOAD if not arg.startswith('--request-timeout=')),
               '-n', 'observability', 'port-forward', '--address',
               '127.0.0.1', 'deployment/telemetry', ':9090']
    with tempfile.TemporaryDirectory() as directory:
        log = Path(directory) / 'tunnel.log'
        with log.open('wb') as output:
            process = subprocess.Popen(command, stdout=output, stderr=output)
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline:
                with log.open('rb') as reader:
                    match = re.search(rb'Forwarding from 127[.]0[.]0[.]1:([0-9]+) -> 9090', reader.read(8192))
                if match:
                    yield 'http://127.0.0.1:' + match[1].decode()
                    return
                if process.poll() is not None:
                    break
                time.sleep(0.1)
            raise OSError('Telemetry tunnel unavailable')
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()


def query(endpoint, expression):
    url = endpoint + '/api/v1/query?' + urlencode({'query': expression, 'timeout': '3s'})
    with HTTP.open(url, timeout=5) as response:
        raw = response.read(65537)
    if len(raw) > 65536:
        raise ValueError('Unexpected telemetry size')
    result = json.loads(raw)
    if result['status'] != 'success' or result['data']['resultType'] != 'vector' or result.get('warnings'):
        raise ValueError('Unexpected query response')
    rows = result['data']['result']
    if len(rows) != 1:
        raise ValueError('Missing or ambiguous sample')
    value = float(rows[0]['value'][1])
    if not math.isfinite(value):
        raise ValueError('Nonfinite sample')
    return value


def quota(endpoint):
    if query(endpoint, QUOTA_OK) != 1:
        raise ValueError('Quota reader unhealthy')
    out = []
    for label, metric in QUOTAS.items():
        used = query(endpoint, fresh(metric, SCOPE + ',kind="used"'))
        hard = query(endpoint, fresh(metric, SCOPE + ',kind="hard"'))
        if used < 0 or hard <= 0:
            raise ValueError('Invalid resource values')
        percent = 100 * used / hard
        if not math.isfinite(percent) or percent > 100000:
            raise ValueError('Invalid ratio')
        out.append(f'{label} {percent:.1f}%')
    return 'Team A namespace quota requests ' + ', '.join(out)


def runtime(endpoint):
    # Timestamp is the collector's own measurement time, not Prometheus scrape time.
    age = query(endpoint, 'time() - ' + fresh('lab_runtime_timestamp'))
    if not 0 <= age < 120:
        return 'Runtime collector stale'
    mode = query(endpoint, fresh('lab_runtime_drill'))
    if mode == 1:
        return 'Runtime drill sample only'
    if mode != 0:
        raise ValueError('Unexpected collector mode')
    values = []
    for metric in ('shells', 'execs', 'unmanaged', 'drops'):
        count = query(endpoint, fresh('lab_runtime_' + metric))
        if count < 0 or not count.is_integer():
            raise ValueError('Unexpected runtime value')
        values.append(f'{metric} {int(count)}')
    # A watch/drill may have changed between queries. Fail closed.
    if query(endpoint, fresh('lab_runtime_drill')) != 0:
        raise ValueError('Collector mode changed')
    return 'Platform runtime watch (not a compromise verdict): ' + ', '.join(values)


def report(reader):
    try:
        with tunnel() as endpoint:
            return reader(endpoint)
    except (OSError, subprocess.SubprocessError, KeyError, IndexError, TypeError, ValueError):
        return UNAVAILABLE


if __name__ == '__main__':
    # Runtime is intentionally operator-only. This command never calls annotate.
    print(report(runtime))
