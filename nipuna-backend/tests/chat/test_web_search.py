"""Tests for built-in internet search, URL fetching, routing, and gateway dispatch."""

from __future__ import annotations

import uuid

import httpx
import pytest
from langchain_core.messages import HumanMessage

from app.models.agent import Agent
from app.models.organization import Organization
from app.services.ai.keyword_router import classify
from app.services.ai.web_search import (
    _DDGHtmlParser,
    _unwrap_ddg_url,
    fetch_webpage,
    search_internet,
)
from app.services.mcp.gateway import execute_tool


def test_ddg_html_parser_and_url_unwrap():
    html = (
        '<div class="result">'
        '<a class="result__a" href="//duckduckgo.com/l/?uddg=https%3A%2F%2Fexample.com%2Fgst">GST Guide</a>'
        '<a class="result__snippet">Updated GST rules for 2026.</a>'
        "</div>"
    )
    parser = _DDGHtmlParser()
    parser.feed(html)
    assert len(parser.results) == 1
    assert parser.results[0]["title"] == "GST Guide"
    assert parser.results[0]["url"] == "https://example.com/gst"
    assert parser.results[0]["snippet"] == "Updated GST rules for 2026."
    assert _unwrap_ddg_url("https://plain.example.com") == "https://plain.example.com"


@pytest.mark.asyncio
async def test_fetch_webpage_blocks_ssrf_and_extracts_text(monkeypatch):
    res_local = await fetch_webpage("http://127.0.0.1:8000/secret")
    assert res_local["result"] is None
    assert "not permitted" in res_local["error"].lower()

    res_meta = await fetch_webpage("http://169.254.169.254/latest/meta-data/")
    assert res_meta["result"] is None
    assert "not permitted" in res_meta["error"].lower()

    res_scheme = await fetch_webpage("file:///etc/passwd")
    assert res_scheme["result"] is None

    monkeypatch.setattr("app.services.ai.web_search._validate_public_url", lambda u: u)

    class _FakeResp:
        status_code = 200
        url = "https://example.com/page"
        headers = {"content-type": "text/html; charset=utf-8"}
        text = "<html><body><h1>Hello</h1><script>evil()</script><p>World</p></body></html>"

        def raise_for_status(self):
            return None

    class _FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url):
            return _FakeResp()

    monkeypatch.setattr(httpx, "AsyncClient", _FakeClient)
    ok = await fetch_webpage("https://example.com/page")
    assert ok["result"]["status_code"] == 200
    assert "Hello" in ok["result"]["content"]
    assert "World" in ok["result"]["content"]
    assert "evil" not in ok["result"]["content"]


@pytest.mark.asyncio
async def test_gateway_executes_web_search(monkeypatch):
    async def fake_ddg(query: str, max_results: int):
        return [{"title": "Nipuna AI", "url": "https://nipuna.ai", "snippet": "AI ops"}]

    monkeypatch.delenv("TAVILY_API_KEY", raising=False)
    monkeypatch.delenv("SERPER_API_KEY", raising=False)
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "tavily_api_key", None)
    monkeypatch.setattr(get_settings(), "serper_api_key", None)
    monkeypatch.setattr("app.services.ai.web_search._search_duckduckgo", fake_ddg)

    out = await execute_tool(
        org_id=str(uuid.uuid4()),
        tool_name="WEB",
        action="WEB_SEARCH",
        params={"query": "Nipuna AI", "max_results": 3},
        db=None,
    )
    assert out["result"]["provider"] == "duckduckgo"
    assert out["result"]["count"] == 1
    assert out["result"]["results"][0]["url"] == "https://nipuna.ai"


def test_keyword_router_routes_web_search_queries():
    assert classify("search the web for latest GST rates").route == "web_search"
    assert classify("what is the current RBI repo rate?").route == "web_search"
    assert classify("weather in Mumbai today").route == "web_search"
    assert classify("summarize https://example.com/pricing").route == "web_search"
    assert classify("what is a ledger?").route == "direct_answer"


@pytest.mark.asyncio
async def test_node_build_tools_includes_web_search_without_integrations(monkeypatch):
    from app.services.ai.langgraph_pipeline import node_build_tools

    async def empty_tools(org_id, db, query=""):
        return {}

    monkeypatch.setattr("app.services.ai.langgraph_pipeline.get_available_tools_for_org", empty_tools)

    org = Organization(id=uuid.uuid4(), name="Test", plan="pro", ai_credits=10, clerk_org_id="org_1")
    agent = Agent(id=uuid.uuid4(), org_id=org.id, name="Nipuna")
    state = {
        "org": org,
        "agent": agent,
        "db": None,
        "route": "web_search",
        "messages": [HumanMessage(content="search the web for RBI repo rate")],
    }
    out = await node_build_tools(state, config={})
    names = {t["name"] for t in out["tools"]}
    assert names == {"web_search", "web_fetch_url"}
    assert out["tool_route_map"]["web_search"] == ("WEB", "WEB_SEARCH")
