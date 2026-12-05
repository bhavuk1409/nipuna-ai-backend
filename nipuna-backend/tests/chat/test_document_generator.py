"""Tests for chat document/report generation (PDF, DOCX, MD), signed download, and routing."""

from __future__ import annotations

import io
import uuid

import pytest
from docx import Document
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import HumanMessage
from pypdf import PdfReader

from app.main import app
from app.models.agent import Agent
from app.models.organization import Organization
from app.services.ai.document_generator import create_document_artifact
from app.services.ai.keyword_router import classify
from app.services.mcp.gateway import execute_tool


_SAMPLE_MD = """\
## Executive Summary
Revenue grew **28% YoY** to ₹4.2Cr in Q3 FY26.

> Cash reserves remain strong at 14 months of runway.

## Key Metrics
| Metric | Q2 | Q3 |
| --- | --- | --- |
| ARR | $1.2M | $1.54M |
| Churn | 2.1% | 1.6% |

- Expanded enterprise tier by 18 accounts
- Reduced cloud spend by 12%
"""


def test_create_pdf_and_docx_artifacts(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.ai.document_generator.GENERATED_DOCS_DIR", tmp_path)

    pdf_out = create_document_artifact(
        title="Q3 Executive Report",
        content=_SAMPLE_MD,
        fmt="pdf",
        subtitle="FY 2026",
        author="Nipuna AI",
    )["result"]
    assert pdf_out["format"] == "PDF"
    assert pdf_out["filename"] == "q3-executive-report.pdf"
    pdf_bytes = (tmp_path / pdf_out["doc_id"] / pdf_out["filename"]).read_bytes()
    assert pdf_bytes.startswith(b"%PDF")
    reader = PdfReader(io.BytesIO(pdf_bytes))
    extracted = "\n".join(p.extract_text() or "" for p in reader.pages)
    assert "Q3 Executive Report" in extracted
    assert "Executive Summary" in extracted

    docx_out = create_document_artifact(
        title="Q3 Executive Report",
        content=_SAMPLE_MD,
        fmt="docx",
    )["result"]
    assert docx_out["format"] == "DOCX"
    assert docx_out["filename"] == "q3-executive-report.docx"
    docx_bytes = (tmp_path / docx_out["doc_id"] / docx_out["filename"]).read_bytes()
    doc = Document(io.BytesIO(docx_bytes))
    all_text = "\n".join(p.text for p in doc.paragraphs)
    assert "Q3 Executive Report" in all_text
    assert len(doc.tables) == 1


@pytest.mark.asyncio
async def test_gateway_and_download_endpoint(tmp_path, monkeypatch):
    monkeypatch.setattr("app.services.ai.document_generator.GENERATED_DOCS_DIR", tmp_path)

    out = await execute_tool(
        org_id=str(uuid.uuid4()),
        tool_name="DOCGEN",
        action="CREATE_DOCUMENT",
        params={"title": "Board Memo", "content": "## Summary\nAll targets met.", "format": "pdf"},
        db=None,
    )
    res = out["result"]
    assert "/api/v1/chat/documents/" in res["download_url"]
    path_only = "/api/v1/chat/documents/" + res["download_url"].split("/api/v1/chat/documents/", 1)[1]

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as ac:
        ok = await ac.get(path_only)
        assert ok.status_code == 200
        assert ok.headers["content-type"].startswith("application/pdf")
        assert ok.content.startswith(b"%PDF")

        bad = await ac.get(path_only.replace("token=", "token=bad"))
        assert bad.status_code == 403


def test_keyword_router_routes_doc_gen():
    assert classify("create a PDF summary of Q3 growth").route == "doc_gen"
    assert classify("create a PDF report of Q3 sales").route in {"doc_gen", "multi_tool", "single_tool"}
    assert classify("generate a Word document summary").route == "doc_gen"
    assert classify("export this as a report").route in {"doc_gen", "single_tool"}


@pytest.mark.asyncio
async def test_node_build_tools_loads_create_document_on_doc_gen(monkeypatch):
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
        "route": "doc_gen",
        "messages": [HumanMessage(content="create a PDF report of Q3 growth")],
    }
    out = await node_build_tools(state, config={})
    names = {t["name"] for t in out["tools"]}
    assert "create_document" in names
    assert out["tool_route_map"]["create_document"] == ("DOCGEN", "CREATE_DOCUMENT")
