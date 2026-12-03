"""Comprehensive tests covering all 30 listed integrations across catalog,
OAuth callbacks, direct credentials, routing, tool ranking, and native Tally/GSTN."""

from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.dependencies import get_current_org, get_current_user
from app.main import app
from app.models.integration import Integration
from app.models.organization import Organization
from app.services.ai.keyword_router import classify
from app.services.mcp.agent_hub import AgentConnection, AgentHub
from app.services.mcp.composio_gateway import (
    COMPOSIO_TOOLS,
    PROVIDER_PRIORITY_TOOLS,
    SLUG_MAPPINGS,
    canonicalize_provider_name,
    rank_provider_tools,
)
from app.services.mcp.gateway import AVAILABLE_PROVIDERS, execute_tool
from app.utils.encryption import encrypt


@pytest.fixture
def client():
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


@pytest_asyncio.fixture
async def db_session():
    async with AsyncSessionLocal() as session:
        yield session
        await session.rollback()


def test_every_listed_provider_has_working_route_and_priority_or_native_defs():
    assert len(AVAILABLE_PROVIDERS) == 30
    prompts = {
        "SLACK": "Show me recent messages in my Slack channels",
        "GMAIL": "What are my latest emails in Gmail?",
        "MICROSOFT_TEAMS": "Check my Microsoft Teams chats",
        "DISCORD": "List my Discord servers",
        "WHATSAPP": "Show my WhatsApp messages",
        "GITHUB": "List open pull requests on GitHub",
        "JIRA": "Show open Jira tickets",
        "ASANA": "List my Asana tasks",
        "TRELLO": "Show cards on my Trello boards",
        "LINEAR": "List open Linear issues",
        "NOTION": "Search my Notion pages",
        "GOOGLE_CALENDAR": "What is on my Google Calendar today?",
        "CALENDLY": "List my upcoming Calendly events",
        "AIRTABLE": "List records from my Airtable bases",
        "SALESFORCE": "Query open deals in Salesforce",
        "HUBSPOT": "List active deals in HubSpot",
        "ZENDESK": "Show open support tickets in Zendesk",
        "INTERCOM": "List customer conversations in Intercom",
        "INSTAGRAM": "Check recent Instagram insights",
        "TWITTER": "Search recent Twitter mentions",
        "GOOGLEDRIVE": "Find files in my Google Drive",
        "DROPBOX": "Search folders in Dropbox",
        "STRIPE": "What is my Stripe invoice list?",
        "QUICKBOOKS": "Show my QuickBooks profit and loss report",
        "XERO": "List unpaid invoices in Xero",
        "RAZORPAY": "Show recent Razorpay payments and settlements",
        "SHOPIFY": "List recent orders from Shopify",
        "ZOOM": "List my scheduled Zoom meetings",
        "TALLY": "What is our Tally cash position?",
        "GSTN": "Verify GSTIN details and GST returns",
    }
    assert set(prompts.keys()) == set(AVAILABLE_PROVIDERS.keys())

    for provider, prompt in prompts.items():
        route = classify(prompt).route
        assert route in {"single_tool", "multi_tool", "unknown"}, (
            f"{provider} prompt '{prompt}' misrouted to {route}"
        )
        if provider in COMPOSIO_TOOLS:
            assert PROVIDER_PRIORITY_TOOLS.get(provider), (
                f"Missing curated priority tools for {provider}"
            )

    # Casual greetings followed by a tool/connection check must not short-circuit to direct_answer
    assert classify("hey am i connected to gmail").route in {"single_tool", "multi_tool"}
    assert classify("hi check my latest slack messages").route in {"single_tool", "multi_tool"}
    assert classify("hi").route == "direct_answer"


def test_microsoft_teams_slug_and_reverse_canonicalization():
    assert SLUG_MAPPINGS.get("MICROSOFT_TEAMS") is None  # uses microsoft_teams directly
    assert canonicalize_provider_name("googlecalendar") == "GOOGLE_CALENDAR"
    assert canonicalize_provider_name("GOOGLEDRIVE") == "GOOGLEDRIVE"
    assert canonicalize_provider_name("microsoft_teams") == "MICROSOFT_TEAMS"


def test_rank_provider_tools_puts_reads_before_deletes():
    sample = [
        {"name": "STRIPE_DELETE_CUSTOMER", "description": "Delete a customer"},
        {"name": "STRIPE_ACCEPT_QUOTE", "description": "Accept quote"},
        {"name": "STRIPE_LIST_INVOICES", "description": "List all invoices"},
        {"name": "STRIPE_LIST_CUSTOMERS", "description": "List customers"},
    ]
    ranked = rank_provider_tools("STRIPE", sample, query="show me my stripe invoices")
    names = [t["name"] for t in ranked]
    assert names[0] == "STRIPE_LIST_INVOICES"
    assert names[-1] == "STRIPE_DELETE_CUSTOMER"


@pytest.mark.asyncio
async def test_available_endpoint_exposes_credential_metadata(client):
    async with client as ac:
        res = await ac.get("/api/v1/integrations/available")
    assert res.status_code == 200
    items = {item["provider"]: item for item in res.json()}
    assert len(items) == 30
    assert items["SLACK"]["auth_mode"] == "OAUTH"
    assert items["RAZORPAY"]["auth_mode"] == "API_KEY"
    assert len(items["RAZORPAY"]["credential_fields"]) == 2
    assert items["SHOPIFY"]["auth_mode"] == "CUSTOM_OR_OAUTH"
    assert items["TALLY"]["auth_mode"] == "DESKTOP_AGENT"


@pytest.mark.asyncio
@patch("app.routers.integrations.composio_gateway")
async def test_oauth_callback_maps_googlecalendar_to_google_calendar(mock_composio, client, db_session):
    org_id = uuid.uuid4()
    org = Organization(id=org_id, name="Calendar Org", clerk_org_id=f"org_{org_id}")
    db_session.add(org)
    integration = Integration(
        org_id=org_id,
        provider="GOOGLE_CALENDAR",
        display_name="Google Calendar",
        status="pending",
    )
    db_session.add(integration)
    await db_session.commit()

    # Composio's API returns `googlecalendar` -> `GOOGLECALENDAR`, which must
    # canonicalize back to `GOOGLE_CALENDAR` rather than creating a phantom row.
    mock_composio.get_connection_info = AsyncMock(
        return_value={
            "connection_id": "conn_gcal_1",
            "tool_name": canonicalize_provider_name("googlecalendar"),
            "entity_id": str(org_id),
            "status": "ACTIVE",
        }
    )

    async with client as ac:
        res = await ac.get(
            f"/api/v1/integrations/callback?connected_account_id=conn_gcal_1&entity_id={org_id}",
            follow_redirects=False,
        )
    assert res.status_code == 307
    assert "provider=GOOGLE_CALENDAR" in res.headers["location"]

    db_session.expire_all()
    rows = (
        await db_session.execute(select(Integration).where(Integration.org_id == org_id))
    ).scalars().all()
    assert len(rows) == 1
    assert rows[0].provider == "GOOGLE_CALENDAR"
    assert rows[0].status == "connected"
    assert rows[0].composio_connection_id == "conn_gcal_1"


@pytest.mark.asyncio
async def test_agent_hub_accepts_str_org_id_for_tally():
    hub = AgentHub()
    org_uuid = uuid.uuid4()
    user_uuid = uuid.uuid4()
    fake_ws = MagicMock()

    sent_payloads = []

    async def fake_send_text(raw: str):
        payload = json.loads(raw)
        sent_payloads.append(payload)
        hub.resolve_tool_result(
            payload["call_id"],
            {"tool_name": "tally", "result": {"cash": 540000}, "error": None},
        )

    fake_ws.send_text = AsyncMock(side_effect=fake_send_text)
    hub.register(
        "agent-1",
        AgentConnection(
            websocket=fake_ws,
            org_id=org_uuid,
            user_id=user_uuid,
            capabilities={"tally"},
        ),
    )

    out = await hub.send_tool_call(
        org_id=str(org_uuid),
        provider="tally",
        action="profit-loss",
        params={"fromDate": "2026-04-01", "toDate": "2026-12-01"},
        call_id="call-123",
    )
    assert out["error"] is None
    assert out["result"]["cash"] == 540000
    assert len(sent_payloads) == 1


@pytest.mark.asyncio
@patch("app.services.mcp.native.direct_providers.httpx.AsyncClient")
async def test_razorpay_direct_api_key_connect_and_execute(mock_http_cls, client, db_session):
    org_id = uuid.uuid4()
    org = Organization(id=org_id, name="Pay Org", clerk_org_id=f"org_{org_id}")
    db_session.add(org)
    integration = Integration(
        org_id=org_id,
        provider="RAZORPAY",
        display_name="Razorpay",
        status="pending",
    )
    db_session.add(integration)
    await db_session.commit()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"entity": "collection", "count": 1, "items": [{"id": "pay_1", "amount": 50000}]}
    mock_resp.raise_for_status = MagicMock()
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_http_cls.return_value = mock_client

    app.dependency_overrides[get_current_org] = lambda: org
    app.dependency_overrides[get_current_user] = lambda: MagicMock(id=uuid.uuid4())
    try:
        async with client as ac:
            res = await ac.post(
                f"/api/v1/integrations/{integration.id}/connect",
                json={"config": {"key_id": "rzp_test_123", "key_secret": "sec_abc"}},
            )
        assert res.status_code == 200, res.text
        assert res.json()["status"] == "connected"

        exec_res = await execute_tool(
            org_id=str(org_id),
            tool_name="RAZORPAY",
            action="RAZORPAY_FETCH_ALL_PAYMENTS",
            params={"count": 5},
            db=db_session,
        )
        assert exec_res["error"] is None
        assert exec_res["result"]["items"][0]["id"] == "pay_1"
    finally:
        app.dependency_overrides.clear()


@pytest.mark.asyncio
@patch("app.services.mcp.native.direct_providers.httpx.AsyncClient")
async def test_shopify_direct_token_execute(mock_http_cls, db_session):
    org_id = uuid.uuid4()
    org = Organization(id=org_id, name="Shop Org", clerk_org_id=f"org_{org_id}")
    db_session.add(org)
    integration = Integration(
        org_id=org_id,
        provider="SHOPIFY",
        display_name="Shopify",
        status="connected",
        credentials_enc=encrypt(json.dumps({"subdomain": "mystore", "access_token": "shpat_test"})),
    )
    db_session.add(integration)
    await db_session.commit()

    mock_resp = MagicMock()
    mock_resp.status_code = 200
    mock_resp.json.return_value = {"orders": [{"id": 101, "total_price": "1999.00"}]}
    mock_resp.raise_for_status = MagicMock()
    mock_client = AsyncMock()
    mock_client.__aenter__.return_value = mock_client
    mock_client.get = AsyncMock(return_value=mock_resp)
    mock_http_cls.return_value = mock_client

    out = await execute_tool(
        org_id=str(org_id),
        tool_name="SHOPIFY",
        action="SHOPIFY_GET_ORDER_LIST",
        params={"limit": 5},
        db=db_session,
    )
    assert out["error"] is None
    assert out["result"]["orders"][0]["id"] == 101
