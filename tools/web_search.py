import ddgs.base
import primp
from ddgs import DDGS
from ddgs.http_client import HttpClient
from typing import Dict, Any
from bs4 import BeautifulSoup
import httpx
import json
import re

# Left out because ddgs 9.16.1 returns unusable results from them: brave (links are
# relative /go/ redirects) and duckduckgo (first result is all titles merged into one).
BACKENDS = 'yahoo,startpage,mojeek,wikipedia'


class DesktopHttpClient(HttpClient):
    """ddgs picks a random browser and system for each search. With a phone,
    Yahoo sends a page that ddgs can't parse; with Safari, an error page. Both
    end as "No results found."."""

    def __init__(self, proxy=None, timeout=10, *, verify=True):
        super().__init__(proxy=proxy, timeout=timeout, verify=verify)
        self.client = primp.Client(proxy=proxy, timeout=timeout, impersonate='chrome', impersonate_os='windows')


ddgs.base.HttpClient = DesktopHttpClient  # ddgs has no setting for this

TOOL_SCHEMA = {
    "type": "function",
    "function": {
        "name": "web_search",
        "description": "Search the web and optionally fetch page content. Supports two modes: 1) search: returns search results with titles, URLs, and snippets; 2) fetch: fetches and parses a URL, returning cleaned text content (truncated to ~8000 chars).",
        "parameters": {
            "type": "object",
            "properties": {
                "mode": {
                    "type": "string",
                    "enum": ["search", "fetch"],
                    "description": "Operation mode: 'search' for web search, 'fetch' for URL content retrieval"
                },
                "query": {
                    "type": "string",
                    "description": "Search query (required for 'search' mode)"
                },
                "url": {
                    "type": "string",
                    "description": "URL to fetch (required for 'fetch' mode)"
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of search results (default: 10, only for 'search' mode)"
                }
            },
            "required": ["mode"]
        }
    }
}


def ddg_search(query: str, max_results: int = 10) -> Dict[str, Any]:
    """Web search: titles, URLs, snippets."""
    try:
        with DDGS() as ddgs:
            results = ddgs.text(query, max_results=max_results, backend=BACKENDS)
            formatted = []
            for r in results:
                formatted.append(f"Title: {r['title']}\nURL: {r['href']}\nSnippet: {r['body']}\n{'-'*50}")
            output = '\n'.join(formatted)
            return {
                'status': 'success',
                'output': output,
                'results_count': len(results),
                'returncode': 0
            }
    except Exception as e:
        # ddgs says "No results found." for blocked requests too
        message = f'{e} The search engines may be blocking or rate-limiting; this is not evidence that nothing exists.'
        return {'status': 'error', 'message': message, 'returncode': 1}


EXA_URL = 'https://mcp.exa.ai/mcp'  # works without a key, at a free rate limit


def exa_search(query: str, max_results: int = 10) -> Dict[str, Any]:
    """Web search through Exa's hosted MCP server. Used when ddg_search fails."""
    try:
        resp = httpx.post(EXA_URL, timeout=30.0, headers={'Accept': 'application/json, text/event-stream'}, json={
            'jsonrpc': '2.0', 'id': 1, 'method': 'tools/call',
            'params': {'name': 'web_search_exa',
                       'arguments': {'query': query, 'objective': query, 'numResults': max_results}}})
        resp.raise_for_status()
        # The reply is an event stream with one "data: {json}" line
        reply = json.loads(re.search(r'^data: (.*)$', resp.text, re.M).group(1))
        if 'error' in reply:
            raise RuntimeError(reply['error'].get('message'))
        text = '\n'.join(c['text'] for c in reply['result']['content'])
        count = len(re.findall(r'^Title: .*\nURL: ', text, re.M))
        if reply['result'].get('isError') or not count:
            raise RuntimeError(text)
        return {'status': 'success', 'output': text, 'results_count': count, 'source': 'exa', 'returncode': 0}
    except Exception as e:
        return {'status': 'error', 'message': str(e), 'returncode': 1}


def ddg_fetch(url: str) -> Dict[str, Any]:
    """Fetch/parse URL: cleaned text (trunc ~8k chars)."""
    try:
        resp = httpx.get(url, timeout=30.0, follow_redirects=True, verify=False)
        resp.raise_for_status()
        soup = BeautifulSoup(resp.text, 'html.parser')
        # Clean: Remove script/style/nav/footer/header
        for elem in soup(['script', 'style', 'nav', 'footer', 'header']):
            elem.decompose()
        text = soup.get_text(separator='\n', strip=True)
        text = re.sub(r'\n+', '\n', text)  # Normalize
        text = text[:8000] + '...' if len(text) > 8000 else text
        return {
            'status': 'success',
            'output': text,
            'url': url,
            'content_length': len(text),
            'returncode': 0
        }
    except Exception as e:
        return {'status': 'error', 'message': str(e), 'returncode': 1}


def execute(args: Dict[str, Any], context: Dict[str, Any]) -> Dict[str, Any]:
    """Execute web search or fetch.
    
    Args:
        args: dict with 'mode', and optionally 'query', 'url', 'max_results'
        context: dict containing:
            - logger: logging interface
            - workdir: current working directory
            - tool_executor: reference for advanced operations
    
    Returns:
        dict with status, output, and metadata
    """
    logger = context.get('logger')
    mode = args.get('mode')
    
    if mode not in ['search', 'fetch']:
        return {'status': 'error', 'message': f"Invalid mode: {mode}. Must be 'search' or 'fetch'"}
    
    if mode == 'search':
        query = args.get('query')
        if not query:
            return {'status': 'error', 'message': "'query' parameter is required for 'search' mode"}
        max_results = args.get('max_results', 10)
        if max_results < 1 or max_results > 50:
            return {'status': 'error', 'message': "'max_results' must be between 1 and 50"}
        if logger:
            logger.info(f"Web search: query='{query}', max_results={max_results}")
        result = ddg_search(query, max_results)
        if result['status'] == 'error':
            fallback = exa_search(query, max_results)
            if fallback['status'] == 'success':
                return fallback
            result['message'] += f" Fallback search (Exa) failed too: {fallback['message']}"
        return result
    
    elif mode == 'fetch':
        url = args.get('url')
        if not url:
            return {'status': 'error', 'message': "'url' parameter is required for 'fetch' mode"}
        # Basic URL validation
        if not url.startswith(('http://', 'https://')):
            return {'status': 'error', 'message': "URL must start with http:// or https://"}
        if logger:
            logger.info(f"Web fetch: url='{url}'")
        return ddg_fetch(url)
