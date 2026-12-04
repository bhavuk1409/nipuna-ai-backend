"""Regression tests for enterprise hardening, multi-tenant isolation, RBAC, and pipeline fixes."""

from __future__ import annotations

import json
import uuid
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from app.database import AsyncSessionLocal
from app.main import app
from app.models.agent import Agent
from app.models.integration import Integration
from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.user import User
from app.services.ai.sql_validator import validate_sql
from app.services.mcp.agent_hub import AgentConnection, AgentHub
from app.services.mcp.gateway import execute_tool, get_available_tools_for_org
from app.services.mcp.native.direct_providers import execute_razorpay_action, execute_shopify_action
from app.services.mcp.native.gstn_server import execute_gstn_action
from app.utils.encryption import encrypt


def test_sql_validator_blocks_string_literal_allowlist_bypass():
    ok, reason = validate_sql("SELECT * FROM users WHERE 'Ledger' = 'Ledger' LIMIT 10")
    assert not ok
    assert "FROM" in reason

    ok_valid, reason_valid = validate_sql("SELECT Name, ClosingBalance FROM $Ledger LIMIT 10")
    assert ok_valid, reason_valid

    ok_duckdb, reason_duckdb = validate_sql("SELECT * FROM bills_outstanding LIMIT 20")
    assert ok_duckdb, reason_duckdb


@pytest.mark.asyncio
async def test_node_build_tools_exposes_all_tally_functions():
    from app.services.ai.langgraph_pipeline import GraphState, node_build_tools

    org = Organization(id=uuid.uuid4(), name="Tally Org", clerk_org_id="org_tally")
    agent = Agent(id=uuid.uuid4(), org_id=org.id, name="Tally Agent", domain="Finance", objective="Help")
    state = GraphState(
        messages=[HumanMessage(content="Show my outstanding receivables in Tally")],
        org=org,
        agent=agent,
        db=AsyncMock(),
        conversation_id="",
        route="single_tool",
    )

    from app.services.ai.tool_definitions import TALLY_TOOLS
    with patch(
        "app.services.ai.langgraph_pipeline.get_available_tools_for_org",
        AsyncMock(return_value={"TALLY": TALLY_TOOLS}),
    ):
        out = await node_build_tools(state, config={})

    names = {t["name"] for t in out["tools"]}
    assert len(names) == 12
    assert "tally_bills_outstanding" in names
    assert "tally_ledger_balance" in names
    assert "tally_stock_summary" in names
    assert "tally_ledger_account" in names
    assert "tally_stock_item_balance" in names
    assert "tally_stock_item_account" in names


@pytest.mark.asyncio
async def test_gateway_direct_razorpay_and_shopify_tools():
    async with AsyncSessionLocal() as db:
        org_id = uuid.uuid4()
        org = Organization(id=org_id, name="Biz Org", clerk_org_id=f"org_{org_id}")
        db.add(org)
        db.add(
            Integration(
                org_id=org_id,
                provider="RAZORPAY",
                display_name="Razorpay",
                status="connected",
                credentials_enc=encrypt(json.dumps({"key_id": "rzp_test_1", "key_secret": "sec_1"})),
            )
        )
        db.add(
            Integration(
                org_id=org_id,
                provider="SHOPIFY",
                display_name="Shopify",
                status="connected",
                credentials_enc=encrypt(json.dumps({"subdomain": "mystore", "access_token": "shpat_1"})),
            )
        )
        await db.commit()

        tools = await get_available_tools_for_org(str(org_id), db)
        assert "RAZORPAY" in tools
        assert any(t["name"] == "RAZORPAY_FETCH_ALL_PAYMENTS" for t in tools["RAZORPAY"])
        assert "SHOPIFY" in tools
        assert any(t["name"] == "SHOPIFY_GET_ORDER_LIST" for t in tools["SHOPIFY"])


@pytest.mark.asyncio
async def test_execute_tool_blocks_disconnected_integration():
    async with AsyncSessionLocal() as db:
        org_id = uuid.uuid4()
        org = Organization(id=org_id, name="Disconnected Org", clerk_org_id=f"org_{org_id}")
        db.add(org)
        db.add(
            Integration(
                org_id=org_id,
                provider="GMAIL",
                display_name="Gmail",
                status="disconnected",
            )
        )
        await db.commit()

        res = await execute_tool(
            org_id=str(org_id),
            tool_name="GMAIL",
            action="GMAIL_FETCH_EMAILS",
            params={},
            db=db,
        )
        assert res["result"] is None
        assert "not connected" in res["error"].lower()


@pytest.mark.asyncio
async def test_direct_providers_and_gstn_reject_path_injection():
    rzp = await execute_razorpay_action(
        "RAZORPAY_FETCH_ORDERS_BY_ID",
        {"order_id": "../refunds"},
        {"key_id": "rzp_test_1", "key_secret": "sec_1"},
    )
    assert rzp["result"] is None
    assert "invalid" in rzp["error"].lower()

    shp = await execute_shopify_action(
        "SHOPIFY_GET_ORDER",
        {"order_id": "123/../../customers"},
        {"subdomain": "mystore", "access_token": "shpat_1"},
    )
    assert shp["result"] is None
    assert "invalid" in shp["error"].lower()

    gstn = await execute_gstn_action(
        "get_gst_returns",
        {"gstin": "29ABCDE1234F1Z5", "period": "../0120"},
        api_key_override="test-key",
    )
    assert gstn["result"] is None
    assert "period" in gstn["error"].lower()


def test_agent_hub_prevents_cross_org_hijack():
    hub = AgentHub()
    org_a = uuid.uuid4()
    org_b = uuid.uuid4()
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()

    assert hub.register(
        "desktop-1",
        AgentConnection(websocket=MagicMock(), org_id=org_a, user_id=user_a, capabilities={"tally"}),
    )
    assert not hub.register(
        "desktop-1",
        AgentConnection(websocket=MagicMock(), org_id=org_b, user_id=user_b, capabilities={"tally"}),
    )


@pytest.mark.asyncio
@patch("app.routers.integrations.composio_gateway")
async def test_oauth_callback_rejects_entity_mismatch(mock_composio):
    victim_org = uuid.uuid4()
    attacker_org = uuid.uuid4()
    mock_composio.get_connection_info = AsyncMock(
        return_value={"entity_id": str(attacker_org), "tool_name": "GMAIL", "status": "ACTIVE"}
    )
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as ac:
        resp = await ac.get(
            f"/api/v1/integrations/callback?connection_id=conn_1&entity_id={victim_org}",
            follow_redirects=False,
        )
    assert resp.status_code == 307
    assert "error=entity_mismatch" in resp.headers["location"]


@pytest.mark.asyncio
async def test_circuit_breaker_open_still_appends_tool_message():
    from app.services.ai.langgraph_pipeline import GraphState, node_execute_tools

    org = Organization(id=uuid.uuid4(), name="CB Org", clerk_org_id="org_cb")
    agent = Agent(id=uuid.uuid4(), org_id=org.id, name="Agent", domain="General", objective="Help")
    ai_msg = AIMessage(
        content="",
        tool_calls=[{"id": "call_cb_1", "name": "gmail_search_emails", "args": {"query": "invoice"}}],
    )
    state = GraphState(
        messages=[HumanMessage(content="find invoice"), ai_msg],
        org=org,
        agent=agent,
        db=AsyncMock(),
        conversation_id="",
        tool_route_map={"gmail_search_emails": ("GMAIL", "GMAIL_SEARCH_EMAILS")},
        tool_evidence={},
        tool_calls_made=0,
        loop_count=0,
    )

    mock_redis = AsyncMock()
    mock_redis.get = AsyncMock(return_value="open")

    with (
        patch("app.services.ai.langgraph_pipeline._redis", AsyncMock(return_value=mock_redis)),
        patch("app.services.ai.langgraph_pipeline._audit_tool_call", AsyncMock()),
    ):
        out = await node_execute_tools(state, config={})

    tool_msgs = [m for m in out["messages"] if isinstance(m, ToolMessage)]
    assert len(tool_msgs) == 1
    assert tool_msgs[0].tool_call_id == "call_cb_1"
    assert "circuit breaker open" in tool_msgs[0].content.lower()
