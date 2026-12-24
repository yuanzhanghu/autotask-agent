#!/usr/bin/env python3
import argparse
from ddgs import DDGS
import httpx
from bs4 import BeautifulSoup

def search(query, max_results=10):
    try:
        with DDGS() as ddgs:
            results = [r for r in ddgs.text(query, max_results=max_results)]
        if results:
            for r in results:
                print(f"Title: {r['title']}")
                print(f"URL: {r['href']}")
                print(f"Snippet: {r['body']}")
                print("---")
        else:
            print("No results found.")
    except Exception as e:
        print(f"Error during search: {e}")

def fetch(url):
    try:
        with httpx.Client() as client:
            resp = client.get(url, timeout=30)
            resp.raise_for_status()
            soup = BeautifulSoup(resp.text, 'html.parser')
            for script in soup(["script", "style", "nav", "header", "footer"]):
                script.decompose()
            text = soup.get_text(separator='\n', strip=True)
            print(text[:8000])
            if len(text) > 8000:
                print("\n... (truncated)")
    except Exception as e:
        print(f"Error during fetch: {e}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="CLI for DuckDuckGo search and content fetch using duckduckgo_search and httpx.")
    subparsers = parser.add_subparsers(dest='command', required=True)
    
    search_parser = subparsers.add_parser('search')
    search_parser.add_argument('query', type=str, help='Search query')
    search_parser.add_argument('--max_results', type=int, default=10, help='Maximum number of results')
    
    fetch_parser = subparsers.add_parser('fetch')
    fetch_parser.add_argument('url', type=str, help='URL to fetch')
    
    args = parser.parse_args()
    
    if args.command == 'search':
        search(args.query, args.max_results)
    elif args.command == 'fetch':
        fetch(args.url)
