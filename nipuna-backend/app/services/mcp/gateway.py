from typing import Any, TypedDict
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from app.services.mcp.composio_gateway import COMPOSIO_TOOLS, ComposioGateway, composio_gateway  # noqa: F401

COMPOSIO_TOOLS_LIST = COMPOSIO_TOOLS


class ProviderMeta(TypedDict, total=False):
    display_name: str
    description: str
    category: str
    tags: list[str]


AVAILABLE_PROVIDERS: dict[str, ProviderMeta] = {
    # ── Collaboration & Communication ────────────────────────────────────────
    "SLACK": {
        "display_name": "Slack",
        "description": "Connect your workspace for real-time notifications and AI-driven collaboration.",
        "category": "Collaboration",
        "tags": ["Popular"],
    },
    "GMAIL": {
        "display_name": "Gmail",
        "description": "Sync your emails and automate end-to-end communication flows.",
        "category": "Collaboration",
        "tags": ["Popular"],
    },
    "MICROSOFT_TEAMS": {
        "display_name": "Microsoft Teams",
        "description": "Send channel alerts and trigger workflows from team conversations.",
        "category": "Collaboration",
        "tags": [],
    },
    "DISCORD": {
        "display_name": "Discord",
        "description": "Post messages and react to events in your Discord servers.",
        "category": "Collaboration",
        "tags": ["New"],
    },
    "WHATSAPP": {
        "display_name": "WhatsApp",
        "description": "Send automated notifications and interact with customers over WhatsApp.",
        "category": "Collaboration",
        "tags": ["Popular", "Indian Market"],
    },
    # ── Project Management ───────────────────────────────────────────────────
    "GITHUB": {
        "display_name": "GitHub",
        "description": "Manage repositories, issues, and pull requests directly from Nipuna AI.",
        "category": "Developer Tools",
        "tags": ["Popular"],
    },
    "JIRA": {
        "display_name": "Jira",
        "description": "Track tasks, bugs, and project progress with full two-way sync.",
        "category": "Project Management",
        "tags": ["Popular"],
    },
    "ASANA": {
        "display_name": "Asana",
        "description": "Organise your work and keep your team on track with task automation.",
        "category": "Project Management",
        "tags": [],
    },
    "TRELLO": {
        "display_name": "Trello",
        "description": "Manage boards and cards; trigger actions from AI insights.",
        "category": "Project Management",
        "tags": [],
    },
    "LINEAR": {
        "display_name": "Linear",
        "description": "Streamline your engineering workflows with AI-powered issue management.",
        "category": "Developer Tools",
        "tags": ["New"],
    },
    # ── Knowledge & Productivity ─────────────────────────────────────────────
    "NOTION": {
        "display_name": "Notion",
        "description": "Sync your knowledge base and auto-generate pages from AI outputs.",
        "category": "Productivity",
        "tags": ["Popular"],
    },
    "GOOGLE_CALENDAR": {
        "display_name": "Google Calendar",
        "description": "Schedule events and let AI manage your calendar intelligently.",
        "category": "Productivity",
        "tags": ["Popular"],
    },
    "CALENDLY": {
        "display_name": "Calendly",
        "description": "Automate scheduling and meeting management with AI-driven availability.",
        "category": "Productivity",
        "tags": ["New"],
    },
    "AIRTABLE": {
        "display_name": "Airtable",
        "description": "Query and update your Airtable bases as a structured data source.",
        "category": "Database",
        "tags": ["New"],
    },
    # ── CRM & Marketing ──────────────────────────────────────────────────────
    "SALESFORCE": {
        "display_name": "Salesforce",
        "description": "Manage your CRM, customer pipelines, and revenue intelligence.",
        "category": "CRM & Marketing",
        "tags": ["Popular"],
    },
    "HUBSPOT": {
        "display_name": "HubSpot",
        "description": "Integrate your marketing, sales hub, and contact management.",
        "category": "CRM & Marketing",
        "tags": ["Popular"],
    },
    "ZENDESK": {
        "display_name": "Zendesk",
        "description": "Streamline customer support tickets and resolve queries with AI.",
        "category": "CRM & Marketing",
        "tags": [],
    },
    "INTERCOM": {
        "display_name": "Intercom",
        "description": "Automate customer messaging and support conversations at scale.",
        "category": "CRM & Marketing",
        "tags": ["New"],
    },
    "INSTAGRAM": {
        "display_name": "Instagram",
        "description": "Monitor brand mentions and automate Instagram business messaging.",
        "category": "CRM & Marketing",
        "tags": ["New"],
    },
    "TWITTER": {
        "display_name": "Twitter / X",
        "description": "Monitor brand mentions and automate posts and DMs.",
        "category": "CRM & Marketing",
        "tags": ["New"],
    },
    # ── Storage ──────────────────────────────────────────────────────────────
    "GOOGLEDRIVE": {
        "display_name": "Google Drive",
        "description": "Read, write, and index your Drive files as an AI knowledge source.",
        "category": "Storage",
        "tags": ["Popular"],
    },
    "DROPBOX": {
        "display_name": "Dropbox",
        "description": "Connect your Dropbox for document retrieval and AI-powered search.",
        "category": "Storage",
        "tags": ["New"],
    },
    # ── Finance & Payments ───────────────────────────────────────────────────
    "STRIPE": {
        "display_name": "Stripe",
        "description": "Access payment data, invoices, and subscription analytics.",
        "category": "Finance & Payments",
        "tags": ["Popular"],
    },
    "QUICKBOOKS": {
        "display_name": "QuickBooks",
        "description": "Sync accounting data, invoices, and financial reports automatically.",
        "category": "Finance & Payments",
        "tags": ["New"],
    },
    "XERO": {
        "display_name": "Xero",
        "description": "Connect your cloud accounting for automated bookkeeping insights.",
        "category": "Finance & Payments",
        "tags": ["New"],
    },
    "RAZORPAY": {
        "display_name": "Razorpay",
        "description": "Access your Indian payment gateway data, settlements, and analytics.",
        "category": "Finance & Payments",
        "tags": ["New", "Indian Market"],
    },
    # ── E-commerce ───────────────────────────────────────────────────────────
    "SHOPIFY": {
        "display_name": "Shopify",
        "description": "Sync orders, inventory, and customer data from your Shopify store.",
        "category": "E-commerce",
        "tags": ["New"],
    },
    # ── Video Conferencing ───────────────────────────────────────────────────
    "ZOOM": {
        "display_name": "Zoom",
        "description": "Schedule meetings and access transcripts from Zoom sessions.",
        "category": "Video Conferencing",
        "tags": ["New"],
    },
    # ── Native Integrations ──────────────────────────────────────────────────
    "TALLY": {
        "display_name": "Tally",
        "description": "Connect your on-premise Tally ERP 9 / Prime accounting data via a local desktop bridge.",
        "category": "Desktop Tools",
        "tags": ["Indian Market"],
    },
    "GSTN": {
        "display_name": "GSTN",
        "description": "Access government GST portal data — verify GSTINs and fetch filing history.",
        "category": "Warehouse & Data Lakes",
        "tags": ["Indian Market"],
    },
}




async def _load_integration_record(db: AsyncSession | None, org_id: str, provider: str):
    if db is None:
        return None
    try:
        from sqlalchemy import select
        from app.models.integration import Integration

        resolved_org_id = UUID(org_id) if isinstance(org_id, str) else org_id
        res = await db.execute(
            select(Integration).where(
                Integration.org_id == resolved_org_id,
                Integration.provider == provider.upper(),
                Integration.status == "connected",
            )
        )
        return res.scalar_one_or_none()
    except Exception:
        return None


def _decrypt_creds(record: Any) -> dict:
    if not record or not getattr(record, "credentials_enc", None):
        return {}
    try:
        import json
        from app.utils.encryption import decrypt

        return json.loads(decrypt(record.credentials_enc)) or {}
    except Exception:
        return {}


async def execute_tool(
    org_id: str,
    tool_name: str,
    action: str,
    params: dict,
    db: AsyncSession | None = None,
) -> dict:
    p_upper = (tool_name or "").upper()
    if p_upper == "WEB":
        from app.services.ai.web_search import execute_web_action
        return await execute_web_action(action, params)
    if p_upper == "DOCGEN":
        from app.services.ai.document_generator import execute_docgen_action
        return await execute_docgen_action(action, params)

    record = await _load_integration_record(db, org_id, p_upper)
    if db is not None and record is None:
        return {
            "tool_name": p_upper,
            "result": None,
            "error": f"Integration '{p_upper}' is not connected for this workspace.",
        }
    creds = _decrypt_creds(record)

    if p_upper == "RAZORPAY" and creds.get("key_id") and creds.get("key_secret"):
        from app.services.mcp.native.direct_providers import execute_razorpay_action
        return await execute_razorpay_action(action, params, creds)

    if p_upper == "SHOPIFY" and creds.get("subdomain") and creds.get("access_token"):
        from app.services.mcp.native.direct_providers import execute_shopify_action
        return await execute_shopify_action(action, params, creds)

    if p_upper in COMPOSIO_TOOLS:
        return await composio_gateway.execute_action(org_id, p_upper, action, params)

    from app.services.mcp.native.tally_server import execute_tally_action
    from app.services.mcp.native.gstn_server import execute_gstn_action

    if p_upper == "TALLY":
        return await execute_tally_action(action, params, org_id)
    if p_upper == "GSTN":
        return await execute_gstn_action(action, params, api_key_override=creds.get("api_key"))

    return {"error": f"Unknown tool: {tool_name}"}


async def check_tool_connectivity(tool_name: str, org_id: str | None = None) -> bool:
    """Checks if a native tool is actually reachable."""
    if tool_name.upper() == "TALLY":
        from app.services.mcp.agent_hub import agent_hub

        resolved_org_id = UUID(org_id) if org_id else None
        return agent_hub.has_capability(org_id=resolved_org_id, capability="tally")

    if tool_name.upper() == "GSTN":
        # GSTN is an external API; we check if the API key is configured
        from app.config import get_settings
        settings = get_settings()
        return hasattr(settings, "gstn_api_key") and bool(settings.gstn_api_key)

    return False


async def get_available_tools_for_org(
    org_id: str | UUID,
    db: AsyncSession,
    query: str = "",
) -> dict[str, list[dict]]:
    """Get all connected tools and their prioritized actions/definitions for an org."""
    import asyncio
    from sqlalchemy import select
    from app.models.integration import Integration
    from uuid import UUID as PyUUID

    resolved_org_id = PyUUID(org_id) if isinstance(org_id, str) else org_id

    result = await db.execute(
        select(Integration).where(
            Integration.org_id == resolved_org_id,
            Integration.status == "connected",
        )
    )
    connected = result.scalars().all()

    tools: dict[str, list[dict]] = {}
    from app.services.ai.tool_definitions import PROVIDER_TOOLS_MAPPING

    composio_providers: list[str] = []
    for integration in connected:
        provider = integration.provider.upper()
        # Direct-credential mode for Razorpay / Shopify (no Composio OAuth connection)
        if (
            provider in ("RAZORPAY", "SHOPIFY")
            and not integration.composio_connection_id
            and integration.credentials_enc
        ):
            tools[provider] = PROVIDER_TOOLS_MAPPING.get(provider, [])
        elif provider in COMPOSIO_TOOLS:
            composio_providers.append(provider)
        elif provider in ("TALLY", "GSTN"):
            tools[provider] = PROVIDER_TOOLS_MAPPING.get(provider, [])

    if composio_providers:
        try:
            results = await asyncio.gather(
                *(composio_gateway.get_available_actions(p, query=query) for p in composio_providers),
                return_exceptions=True,
            )
        except TypeError:
            # Fallback for unit tests that mock `get_available_actions(provider)` with 1 arg
            results = await asyncio.gather(
                *(composio_gateway.get_available_actions(p) for p in composio_providers),
                return_exceptions=True,
            )

        for p, actions in zip(composio_providers, results):
            if isinstance(actions, list) and actions:
                tools[p] = actions

    return tools
