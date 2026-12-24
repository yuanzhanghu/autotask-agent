import ddgs
from typing import Dict, Any
from bs4 import BeautifulSoup
import httpx
import re

client = ddgs.DDGS()  # Persistent; rate-limit safe

def ddg_search(query: str, max_results: int = 10) -> Dict[str, Any]:
    """DDG search: titles, URLs, snippets."""
    try:
        results = client.text(query, max_results=max_results)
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
        return {'status': 'error', 'message': str(e), 'returncode': 1}

def ddg_fetch(url: str) -> Dict[str, Any]:
    """Fetch/parse URL: cleaned text (trunc ~8k chars)."""
    try:
        resp = httpx.get(url, timeout=30.0)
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