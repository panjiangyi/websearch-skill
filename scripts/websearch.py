#!/usr/bin/env python
"""No-key Baidu web search and direct page fetching.

This script intentionally uses only Python standard library modules so the skill
can be copied into other projects without dependency installation.
"""

from __future__ import annotations

import argparse
import gzip
import html
import json
import re
import textwrap
import urllib.error
import urllib.parse
import urllib.request
import zlib
from html.parser import HTMLParser
from typing import Any


BAIDU_SEARCH_URL = "https://www.baidu.com/s"
DEFAULT_TIMEOUT = 20
DEFAULT_MAX_CHARS = 15000
USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


class WebsearchError(Exception):
    def __init__(self, code: str, message: str, setup_hint: str | None = None):
        super().__init__(message)
        self.code = code
        self.message = message
        self.setup_hint = setup_hint


class ReadableHTMLParser(HTMLParser):
    BLOCK_TAGS = {
        "article",
        "aside",
        "blockquote",
        "br",
        "div",
        "footer",
        "h1",
        "h2",
        "h3",
        "h4",
        "h5",
        "h6",
        "header",
        "li",
        "main",
        "nav",
        "ol",
        "p",
        "pre",
        "section",
        "table",
        "td",
        "th",
        "tr",
        "ul",
    }
    SKIP_TAGS = {"script", "style", "noscript", "svg", "canvas"}

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.title_parts: list[str] = []
        self.skip_depth = 0
        self.in_title = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS:
            self.skip_depth += 1
            return
        if tag == "title":
            self.in_title = True
            return
        if self.skip_depth == 0 and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in self.SKIP_TAGS and self.skip_depth:
            self.skip_depth -= 1
            return
        if tag == "title":
            self.in_title = False
            return
        if self.skip_depth == 0 and tag in self.BLOCK_TAGS:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        text = data.strip()
        if not text:
            return
        if self.in_title:
            self.title_parts.append(text)
        else:
            self.parts.append(text)
            self.parts.append(" ")

    @property
    def title(self) -> str:
        return normalize_space(" ".join(self.title_parts))

    @property
    def text(self) -> str:
        raw = "".join(self.parts)
        lines = [normalize_space(line) for line in raw.splitlines()]
        lines = [line for line in lines if line]
        return "\n\n".join(lines)


class AnchorParser(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.anchors: list[dict[str, str]] = []
        self._current: dict[str, str] | None = None
        self._text: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() != "a":
            return
        attr_map = {name.lower(): value or "" for name, value in attrs}
        href = attr_map.get("href", "")
        if not href:
            return
        self._current = {"href": href}
        self._text = []

    def handle_endtag(self, tag: str) -> None:
        if tag.lower() != "a" or self._current is None:
            return
        title = normalize_space(" ".join(self._text))
        if title:
            self._current["title"] = title
            self.anchors.append(self._current)
        self._current = None
        self._text = []

    def handle_data(self, data: str) -> None:
        if self._current is not None:
            self._text.append(data)


def normalize_space(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def normalize_extracted_text(value: str) -> str:
    value = html.unescape(value)
    value = re.sub(r"\r\n?", "\n", value)
    value = re.sub(r"\n{3,}", "\n\n", value)
    value = "\n".join(line.rstrip() for line in value.splitlines())
    return textwrap.dedent(value).strip()


def strip_tags(value: str) -> str:
    value = re.sub(r"(?is)<(script|style|noscript).*?</\1>", " ", value)
    value = re.sub(r"(?s)<[^>]+>", " ", value)
    return normalize_space(value)


def truncate(value: str, max_chars: int) -> tuple[str, bool]:
    if max_chars <= 0 or len(value) <= max_chars:
        return value, False
    return value[:max_chars].rstrip(), True


def emit(payload: dict[str, Any], exit_code: int = 0) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))
    raise SystemExit(exit_code)


def emit_error(error: WebsearchError, operation: str) -> None:
    payload: dict[str, Any] = {
        "ok": False,
        "operation": operation,
        "provider": "baidu" if operation == "search" else "direct",
        "error": {"code": error.code, "message": error.message},
    }
    if error.setup_hint:
        payload["setup_hint"] = error.setup_hint
    emit(payload, 1)


def request_text(url: str, timeout: int = DEFAULT_TIMEOUT) -> tuple[str, str]:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
            "Accept-Encoding": "gzip, deflate",
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final_url = response.geturl()
            charset = response.headers.get_content_charset() or "utf-8"
            body = response.read()
            encoding = (response.headers.get("Content-Encoding") or "").lower()
            if "gzip" in encoding:
                body = gzip.decompress(body)
            elif "deflate" in encoding:
                body = zlib.decompress(body)
            text = body.decode(charset, errors="replace")
            return final_url, text
    except urllib.error.HTTPError as exc:
        raise WebsearchError("http_error", f"HTTP {exc.code} while fetching {url}") from exc
    except urllib.error.URLError as exc:
        raise WebsearchError("network_error", str(exc.reason)) from exc


def resolve_redirect(url: str, timeout: int = DEFAULT_TIMEOUT) -> str:
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.7",
            "Accept-Encoding": "gzip, deflate",
            "User-Agent": USER_AGENT,
        },
        method="GET",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            final_url = response.geturl()
            if not is_baidu_redirect(final_url):
                return final_url
            snippet = response.read(4096).decode(response.headers.get_content_charset() or "utf-8", errors="replace")
    except urllib.error.HTTPError as exc:
        final_url = exc.geturl()
        if final_url and not is_baidu_redirect(final_url):
            return final_url
        return url
    except urllib.error.URLError:
        return url

    meta_match = re.search(r"(?is)url=['\"]?([^'\" >]+)", snippet)
    if meta_match:
        return html.unescape(meta_match.group(1))
    href_match = re.search(r"(?is)<a[^>]+href=['\"]([^'\"]+)['\"]", snippet)
    if href_match:
        return html.unescape(href_match.group(1))
    return url


def validate_url(url: str) -> str:
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        raise WebsearchError("invalid_url", "URL must include http:// or https:// and a hostname.")
    return url


def absolutize_baidu_url(url: str) -> str:
    if url.startswith("//"):
        return f"https:{url}"
    if url.startswith("/"):
        return urllib.parse.urljoin("https://www.baidu.com", url)
    return url


def is_baidu_redirect(url: str) -> bool:
    parsed = urllib.parse.urlparse(url)
    hostname = parsed.hostname or ""
    return hostname.endswith("baidu.com") and parsed.path.startswith("/link")


def extract_baidu_snippet(html_text: str, start: int) -> str:
    if start < 0:
        return ""
    window = html_text[start : start + 4000]
    patterns = [
        r'(?is)<div[^>]+class=["\'][^"\']*c-abstract[^"\']*["\'][^>]*>(.*?)</div>',
        r'(?is)<div[^>]+class=["\'][^"\']*abstract[^"\']*["\'][^>]*>(.*?)</div>',
        r'(?is)<span[^>]+class=["\'][^"\']*content-right_[^"\']*["\'][^>]*>(.*?)</span>',
    ]
    for pattern in patterns:
        match = re.search(pattern, window)
        if match:
            return strip_tags(match.group(1))
    return ""


def extract_baidu_results(html_text: str, max_results: int, timeout: int) -> list[dict[str, Any]]:
    parser = AnchorParser()
    parser.feed(html_text)
    parser.close()

    results: list[dict[str, Any]] = []
    seen: set[str] = set()

    for anchor in parser.anchors:
        baidu_url = absolutize_baidu_url(anchor["href"])
        if not is_baidu_redirect(baidu_url):
            continue

        title = anchor.get("title", "")
        if not title or title in {"百度快照", "更多", "查看详情"}:
            continue

        resolved_url = resolve_redirect(baidu_url, timeout=timeout)
        resolved_host = urllib.parse.urlparse(resolved_url).hostname or ""
        if resolved_host.endswith("baidu.com") and "/transpage" in urllib.parse.urlparse(resolved_url).path:
            continue
        if resolved_url in seen:
            continue
        seen.add(resolved_url)

        href_index = html_text.find(anchor["href"])
        result = {
            "title": title,
            "url": resolved_url,
            "baidu_url": baidu_url,
            "snippet": extract_baidu_snippet(html_text, href_index),
            "source": "baidu",
        }
        results.append(result)
        if len(results) >= max_results:
            break

    return results


def fetch_direct(url: str, max_chars: int, timeout: int) -> dict[str, Any]:
    final_url, html_text = request_text(validate_url(url), timeout=timeout)
    parser = ReadableHTMLParser()
    parser.feed(html_text)
    parser.close()
    content = normalize_extracted_text(parser.text)
    if not content:
        raise WebsearchError("empty_content", "Direct fetch succeeded but no readable text was extracted.")
    content, was_truncated = truncate(content, max_chars)
    return {
        "ok": True,
        "operation": "fetch",
        "provider": "direct",
        "url": final_url,
        "title": parser.title,
        "content": content,
        "truncated": was_truncated,
    }


def search_baidu(query: str, max_results: int, timeout: int, crawl: bool, crawl_max_chars: int) -> dict[str, Any]:
    search_url = f"{BAIDU_SEARCH_URL}?wd={urllib.parse.quote_plus(query)}&rn={max_results}"
    final_url, html_text = request_text(search_url, timeout=timeout)

    if "百度安全验证" in html_text or "verify.baidu.com" in final_url or "请输入验证码" in html_text:
        raise WebsearchError(
            "blocked_by_baidu",
            "Baidu returned a verification or anti-bot page.",
            "Retry later or use a normal browser/network session.",
        )

    results = extract_baidu_results(html_text, max_results=max_results, timeout=timeout)
    if not results:
        raise WebsearchError(
            "empty_results",
            "No Baidu result links were parsed from the search page.",
            "Baidu markup may have changed or the request may have been blocked.",
        )

    if crawl:
        for result in results:
            try:
                fetched = fetch_direct(result["url"], max(100, crawl_max_chars), timeout)
                result["content"] = fetched["content"]
                result["content_title"] = fetched["title"]
                result["truncated"] = fetched["truncated"]
            except WebsearchError as exc:
                result["fetch_error"] = {"code": exc.code, "message": exc.message}

    return {
        "ok": True,
        "operation": "search",
        "provider": "baidu",
        "query": query,
        "search_url": search_url,
        "results": results,
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="No-key Baidu search and direct webpage fetch.")
    subparsers = parser.add_subparsers(dest="operation", required=True)

    search_parser = subparsers.add_parser("search", help="Search Baidu by parsing its HTML result page")
    search_parser.add_argument("query")
    search_parser.add_argument("--max-results", type=int, default=5)
    search_parser.add_argument("--crawl", action="store_true", help="Fetch readable content from parsed result URLs")
    search_parser.add_argument("--crawl-max-chars", type=int, default=2000)
    search_parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)

    fetch_parser = subparsers.add_parser("fetch", help="Fetch readable content from a known URL")
    fetch_parser.add_argument("url")
    fetch_parser.add_argument("--max-chars", type=int, default=DEFAULT_MAX_CHARS)
    fetch_parser.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT)

    return parser


def main() -> None:
    parser = build_parser()
    args = parser.parse_args()
    try:
        if args.operation == "search":
            emit(
                search_baidu(
                    args.query,
                    max_results=max(1, min(args.max_results, 20)),
                    timeout=args.timeout,
                    crawl=args.crawl,
                    crawl_max_chars=args.crawl_max_chars,
                )
            )
        if args.operation == "fetch":
            emit(fetch_direct(args.url, max(100, args.max_chars), args.timeout))
    except WebsearchError as exc:
        emit_error(exc, args.operation)


if __name__ == "__main__":
    main()
