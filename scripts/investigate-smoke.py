"""Explicit, opt-in real local model smoke through the public dashboard HTTP seam (ADR 0005)."""
import argparse
import json
import os
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, urlopen


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', required=True, help='Local dashboard URL whose server runs the real local model')
    parser.add_argument('--incident', required=True, help='Existing saved incident ID reviewed by a human')
    args = parser.parse_args()
    endpoint = urlsplit(args.url)
    if (endpoint.scheme != 'http' or endpoint.hostname not in ('127.0.0.1', 'localhost') or
            endpoint.username or endpoint.password or endpoint.path not in ('', '/') or endpoint.query or endpoint.fragment):
        parser.error('--url must be the local loopback HTTP dashboard origin')
    if os.environ.get('EMBODIQ_LIVE_SMOKE') != '1':
        parser.exit(2, 'Not run: set EMBODIQ_LIVE_SMOKE=1 explicitly to authorize one real local model investigation.\n')
    base = args.url.rstrip('/')
    def read(route, body=None, token=None):
        headers = {'Content-Type': 'application/json', 'Origin': base}
        if token:
            headers['X-Embodiq-Token'] = token
        request = Request(base + route, data=json.dumps(body).encode() if body is not None else None, headers=headers)
        with urlopen(request, timeout=10) as response:
            return json.load(response)
    try:
        agents = read('/api/agents')
        if agents['availability'] != 'configured' or agents['environment'] != 'local_runtime':
            parser.exit(2, 'Not run: the server has no local model. Run uv run python -m embodiq setup-model first. '
                           'A fake local model does not qualify as live validation.\n')
        saved = read('/api/incidents')
        incident = read('/api/incidents/' + args.incident)
        run = read('/api/incidents/' + args.incident + '/investigations', {'version': incident['version']}, saved['write_token'])
        until = time.monotonic() + 65
        while run['status'] in ('queued', 'running') and time.monotonic() < until:
            time.sleep(.5)
            run = read('/api/investigations/' + run['id'])
        print(json.dumps({key: run[key] for key in ('id', 'provider', 'environment', 'model', 'status', 'rounds', 'tool_calls', 'error')}, indent=2))
        if run['status'] != 'completed':
            return 1
        print('Local model completed a server-validated report; physical cause remains unresolved. Review its cited report in Agents.')
        return 0
    except (HTTPError, URLError, ValueError, KeyError):
        parser.exit(1, 'Smoke request failed; review the dashboard run/error state. No live pass recorded.\n')


if __name__ == '__main__':
    sys.exit(main())
