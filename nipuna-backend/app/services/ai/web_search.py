"""Built-in internet search and webpage fetch tools for the AI chat pipeline."""

from __future__ import annotations

import ipaddress
import logging
import os
import re
import socket
from html.parser import HTMLParser
from typing import Any
from urllib.parse import parse_qs, unquote, urlparse

import httpx

logger = logging.getLogger(__name__)

_DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

WEB_SEARCH_TOOLS: list[dict[str, Any]] = [
    {
        "name": "web_search",
        "description": (
            "Search the live internet for current information, news, facts, pricing, "
            "regulations, companies, documentation, or real-time updates. "
            "Returns titles, URLs, and snippets."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "The search query (e.g. 'latest GST rate on SaaS in India 2026')",
                },
                "max_results": {
                    "type": "integer",
                    "description": "Maximum number of search results to return (1-10, default 5)",
                },
            },
            "required": ["query"],
        },
        "provider": "WEB",
        "action": "WEB_SEARCH",
    },
    {
        "name": "web_fetch_url",
        "description": (
            "Fetch and read the main text content of a specific public webpage URL "
            "(for example, a URL returned by web_search or pasted by the user)."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "url": {
                    "type": "string",
                    "description": "Full https:// or http:// URL of the public webpage to read",
                },
            },
            "required": ["url"],
        },
        "provider": "WEB",
        "action": "WEB_FETCH_URL",
    },
]


class _DDGHtmlParser(HTMLParser):
    """Lightweight HTML parser for DuckDuckGo's HTML search results."""

    def __init__(self) -> None:
        super().__init__()
        self.results: list[dict[str, str]] = []
        self._in_title_link = False
        self._in_snippet = False
        self._current_title: list[str] = []
        self._current_snippet: list[str] = []
        self._current_url = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        cls = attr_map.get("class") or ""
        if tag == "a" and "result__a" in cls:
            self._in_title_link = True
            self._current_title = []
            href = attr_map.get("href") or ""
            self._current_url = _unwrap_ddg_url(href)
        elif tag in ("a", "div", "span") and "result__snippet" in cls:
            self._in_snippet = True
            self._current_snippet = []

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self._in_title_link:
            self._in_title_link = False
        elif tag in ("a", "div", "span") and self._in_snippet:
            self._in_snippet = False
            title = " ".join("".join(self._current_title).split()).strip()
            snippet = " ".join("".join(self._current_snippet).split()).strip()
            if title and self._current_url:
                self.results.append(
                    {"title": title, "url": self._current_url, "snippet": snippet}
                )
            self._current_title = []
            self._current_snippet = []
            self._current_url = ""

    def handle_data(self, data: str) -> None:
        if self._in_title_link:
            self._current_title.append(data)
        elif self._in_snippet:
            self._current_snippet.append(data)


def _unwrap_ddg_url(href: str) -> str:
    if href.startswith("//"):
        href = "https:" + href
    parsed = urlparse(href)
    if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
        qs = parse_qs(parsed.query)
        uddg = qs.get("uddg", [])
        if uddg:
            return unquote(uddg[0])
    return href


def _validate_public_url(url: str) -> str:
    """Ensure URL is http(s) and does not point to localhost or private/internal networks."""
    cleaned = (url or "").strip()
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError("URL must start with http:// or https:// and include a valid host.")

    hostname = (parsed.hostname or "").strip().lower()
    if not hostname or hostname in ("localhost", "localhost.localdomain"):
        raise ValueError("Access to local/internal hosts is not permitted.")

    try:
        infos = socket.getaddrinfo(hostname, None)
    except socket.gaierror as exc:
        raise ValueError(f"Could not resolve host '{hostname}'.") from exc

    for info in infos:
        ip_str = info[4][0]
        try:
            ip_obj = ipaddress.ip_address(ip_str)
        except ValueError:
            continue
        if (
            ip_obj.is_private
            or ip_obj.is_loopback
            or ip_obj.is_link_local
            or ip_obj.is_multicast
            or ip_obj.is_reserved
            or ip_obj.is_unspecified
        ):
            raise ValueError("Access to private or internal network addresses is not permitted.")

    return cleaned


def _html_to_text(html: str, max_chars: int = 12_000) -> str:
    cleaned = re.sub(r"<(script|style|noscript|svg)[^>]*>.*?</\1>", " ", html, flags=re.DOTALL | re.IGNORECASE)
    cleaned = re.sub(r"<br\s*/?>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"</(p|div|li|tr|h[1-6]|section|article)>", "\n", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"<[^>]+>", " ", cleaned)
    cleaned = unquote(cleaned)
    lines = [" ".join(line.split()) for line in cleaned.splitlines()]
    text = "\n".join(line for line in lines if line)
    if len(text) > max_chars:
        text = text[:max_chars].rstrip() + "\n\n[... webpage content truncated ...]"
    return text


async def _search_tavily(query: str, max_results: int, api_key: str) -> list[dict[str, str]]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://api.tavily.com/search",
            json={
                "api_key": api_key,
                "query": query,
                "max_results": max_results,
                "include_answer": False,
            },
        )
        resp.raise_for_status()
        data = resp.json()
        return [
            {
                "title": str(r.get("title") or ""),
                "url": str(r.get("url") or ""),
                "snippet": str(r.get("content") or ""),
            }
            for r in (data.get("results") or [])[:max_results]
        ]


async def _search_serper(query: str, max_results: int, api_key: str) -> list[dict[str, str]]:
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.post(
            "https://google.serper.dev/search",
            headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            json={"q": query, "num": max_results},
        )
        resp.raise_for_status()
        data = resp.json()
        return [
            {
                "title": str(r.get("title") or ""),
                "url": str(r.get("link") or ""),
                "snippet": str(r.get("snippet") or ""),
            }
            for r in (data.get("organic") or [])[:max_results]
        ]


async def _search_duckduckgo(query: str, max_results: int) -> list[dict[str, str]]:
    headers = {"User-Agent": _DEFAULT_USER_AGENT}
    async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=headers) as client:
        resp = await client.post(
            "https://html.duckduckgo.com/html/",
            data={"q": query},
        )
        if resp.status_code == 200 and resp.text:
            parser = _DDGHtmlParser()
            parser.feed(resp.text)
            if parser.results:
                return parser.results[:max_results]

        # Fallback to DuckDuckGo Instant Answer API
        ia = await client.get(
            "https://api.duckduckgo.com/",
            params={"q": query, "format": "json", "no_html": "1", "skip_disambig": "1"},
        )
        if ia.status_code == 200:
            payload = ia.json()
            out: list[dict[str, str]] = []
            if payload.get("AbstractText") and payload.get("AbstractURL"):
                out.append(
                    {
                        "title": payload.get("Heading") or query,
                        "url": payload["AbstractURL"],
                        "snippet": payload["AbstractText"],
                    }
                )
            for topic in payload.get("RelatedTopics") or []:
                if isinstance(topic, dict) and topic.get("Text") and topic.get("FirstURL"):
                    out.append(
                        {
                            "title": topic["Text"].split(" - ")[0][:80],
                            "url": topic["FirstURL"],
                            "snippet": topic["Text"],
                        }
                    )
                if len(out) >= max_results:
                    break
            return out[:max_results]
    return []


async def search_internet(query: str, max_results: int = 5) -> dict[str, Any]:
    """Run an internet search using Tavily, Serper, or DuckDuckGo."""
    cleaned = (query or "").strip()
    if not cleaned:
        return {"result": None, "error": "Search query cannot be empty."}

    limit = max(1, min(int(max_results or 5), 10))
    from app.config import get_settings
    settings = get_settings()
    tavily_key = (os.getenv("TAVILY_API_KEY") or settings.tavily_api_key or "").strip()
    serper_key = (os.getenv("SERPER_API_KEY") or settings.serper_api_key or "").strip()

    provider = "duckduckgo"
    results: list[dict[str, str]] = []
    try:
        if tavily_key:
            provider = "tavily"
            results = await _search_tavily(cleaned, limit, tavily_key)
        elif serper_key:
            provider = "serper"
            results = await _search_serper(cleaned, limit, serper_key)
        else:
            results = await _search_duckduckgo(cleaned, limit)
    except Exception as exc:
        logger.warning("Internet search (%s) failed: %s", provider, exc)
        return {"result": None, "error": f"Internet search failed: {exc}"}

    return {
        "result": {
            "query": cleaned,
            "provider": provider,
            "count": len(results),
            "results": results,
        }
    }


async def fetch_webpage(url: str, max_chars: int = 12_000) -> dict[str, Any]:
    """Fetch and extract readable text from a public URL."""
    try:
        safe_url = _validate_public_url(url)
    except ValueError as exc:
        return {"result": None, "error": str(exc)}

    headers = {"User-Agent": _DEFAULT_USER_AGENT}
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=headers) as client:
            resp = await client.get(safe_url)
            resp.raise_for_status()
            ctype = (resp.headers.get("content-type") or "").lower()
            if "text/html" in ctype or "xhtml" in ctype:
                content = _html_to_text(resp.text, max_chars=max_chars)
            elif ctype.startswith("text/") or "json" in ctype or "xml" in ctype:
                content = resp.text[:max_chars]
            else:
                return {
                    "result": None,
                    "error": f"Unsupported content-type '{ctype}' for webpage reading.",
                }
            return {
                "result": {
                    "url": str(resp.url),
                    "status_code": resp.status_code,
                    "content": content,
                }
            }
    except Exception as exc:
        logger.warning("Webpage fetch failed for %s: %s", safe_url, exc)
        return {"result": None, "error": f"Could not fetch URL: {exc}"}


async def execute_web_action(action: str, params: dict[str, Any]) -> dict[str, Any]:
    """Dispatch built-in WEB tool actions."""
    act = (action or "").upper()
    if act in ("WEB_SEARCH", "SEARCH"):
        return await search_internet(
            query=str(params.get("query") or ""),
            max_results=int(params.get("max_results") or 5),
        )
    if act in ("WEB_FETCH_URL", "FETCH_URL"):
        return await fetch_webpage(url=str(params.get("url") or ""))
    return {"result": None, "error": f"Unknown WEB action: {action}"}
