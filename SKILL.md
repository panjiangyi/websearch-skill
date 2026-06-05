---
name: websearch
description: Search Baidu without API keys by downloading Baidu result pages, parsing result links, resolving Baidu redirect URLs, and optionally crawling readable page content. Use when Codex needs no-key keyword search, source discovery, web citations, or clean text extraction from known URLs in any project.
---

# Websearch

## Quick Start

Use `scripts/websearch.py`. It uses only Python standard library modules and prints stable JSON.

```bash
python scripts/websearch.py search "关键词" --max-results 5
python scripts/websearch.py search "关键词" --max-results 5 --crawl
python scripts/websearch.py fetch "https://example.com" --max-chars 15000
```

No API key is required. Search works by downloading `https://www.baidu.com/s?wd=<encoded keywords>`, parsing Baidu result anchors, following Baidu redirect URLs, and returning resolved target URLs.

## Workflow

For keyword search, run `search`, inspect `results[].url`, then run `fetch` on relevant URLs if `--crawl` was not used.

Use `--crawl` when the task benefits from fetching page text immediately. Crawling is best-effort: individual fetch failures are stored per result as `fetch_error` instead of failing the whole search.

Always cite the URLs used in the final answer. Treat Baidu parsing as best-effort because search-page markup, anti-bot behavior, and regional output can change.

## Output Contract

Successful search:

```json
{
  "ok": true,
  "operation": "search",
  "provider": "baidu",
  "query": "关键词",
  "search_url": "https://www.baidu.com/s?wd=...",
  "results": [
    {
      "title": "Result title",
      "url": "https://target.example/page",
      "baidu_url": "https://www.baidu.com/link?url=...",
      "snippet": "Parsed summary",
      "source": "baidu"
    }
  ]
}
```

Successful fetch:

```json
{
  "ok": true,
  "operation": "fetch",
  "provider": "direct",
  "url": "https://example.com",
  "title": "Page title",
  "content": "Readable text",
  "truncated": false
}
```

Errors use `ok: false` with `error.code`, `error.message`, and, when useful, `setup_hint`.
