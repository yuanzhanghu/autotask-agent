"""Search against the real network. The other web_search tests replace DDGS with
a mock, so they pass even when the installed ddgs/primp versions don't work together."""
import re
import socket

import pytest

from tools.web_search import ddg_search, exa_search

UNAVAILABLE = ('No results', 'timed out', 'onnect')


def test_search_returns_results():
    try:
        socket.create_connection(('duckduckgo.com', 443), timeout=5).close()
    except OSError:
        pytest.skip('no network')
    for _ in range(3):
        result = ddg_search('python programming language', max_results=10)
        if result['status'] == 'success':
            urls = re.findall(r'^URL: (.*)$', result['output'], re.M)
            titles = re.findall(r'^Title: (.*)$', result['output'], re.M)
            assert urls and all(u.startswith('http') for u in urls), urls
            assert all(len(t) < 300 for t in titles), titles  # several results merged into one
            return
        # Rate-limited or unreachable engines are not our bug; anything else is.
        assert any(s in result['message'] for s in UNAVAILABLE), result['message']
    pytest.skip(f"search engines unavailable: {result['message']}")


def test_exa_returns_results():
    result = exa_search('python programming language', max_results=3)
    if result['status'] == 'error' and any(s in result['message'] for s in ('429', 'timed out', 'onnect', 'resolution')):
        pytest.skip(result['message'])
    assert result['status'] == 'success', result
    assert result['results_count'] == 3
    assert re.search(r'^URL: http', result['output'], re.M)
