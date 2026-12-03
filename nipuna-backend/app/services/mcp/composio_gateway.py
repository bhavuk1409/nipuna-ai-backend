"""Composio SDK gateway for third-party tool integrations.

Uses Composio from the composio SDK to manage OAuth connections
and execute actions on connected tools like Gmail, Slack, GitHub, etc.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Any

from app.config import get_settings

logger = logging.getLogger(__name__)

COMPOSIO_TOOLS = [
    # Collaboration & Communication
    "SLACK", "GMAIL", "MICROSOFT_TEAMS", "DISCORD", "WHATSAPP",
    # Project Management
    "GITHUB", "JIRA", "ASANA", "TRELLO", "LINEAR",
    # Knowledge & Productivity
    "NOTION", "GOOGLE_CALENDAR", "CALENDLY", "AIRTABLE",
    # CRM & Marketing
    "SALESFORCE", "HUBSPOT", "ZENDESK", "INTERCOM", "INSTAGRAM", "TWITTER",
    # Storage
    "GOOGLEDRIVE", "DROPBOX",
    # Finance & Payments
    "STRIPE", "QUICKBOOKS", "XERO", "RAZORPAY",
    # E-commerce
    "SHOPIFY",
    # Video Conferencing
    "ZOOM",
]

# Composio toolkit slugs that differ from our canonical provider key.
# Note: Microsoft Teams' live toolkit slug on Composio is "microsoft_teams".
SLUG_MAPPINGS: dict[str, str] = {
    "GOOGLE_CALENDAR": "googlecalendar",
    "GOOGLEDRIVE": "googledrive",
}

REVERSE_SLUG_MAPPINGS: dict[str, str] = {
    slug.upper(): provider for provider, slug in SLUG_MAPPINGS.items()
}

# Toolkits on Composio that do NOT offer Composio-managed OAuth2/OAUTH1 out of the box
# and therefore require user-provided credentials (API key or OAuth app keys).
TOOLKITS_REQUIRING_CREDENTIALS: dict[str, dict[str, Any]] = {
    "RAZORPAY": {
        "auth_mode": "API_KEY",
        "title": "Connect Razorpay",
        "subtitle": "Enter your Razorpay API Key ID & Secret (or OAuth app credentials) to read payments, invoices, orders, refunds, and settlements.",
        "fields": [
            {"key": "key_id", "label": "Key ID", "placeholder": "rzp_live_... or rzp_test_...", "secret": False, "required": True},
            {"key": "key_secret", "label": "Key Secret", "placeholder": "Razorpay Key Secret", "secret": True, "required": True},
        ],
    },
    "SHOPIFY": {
        "auth_mode": "CUSTOM_OR_OAUTH",
        "title": "Connect Shopify Store",
        "subtitle": "Connect via your Shopify Admin API Access Token (recommended) or custom OAuth App credentials.",
        "fields": [
            {"key": "subdomain", "label": "Store Subdomain", "placeholder": "your-store (without .myshopify.com)", "secret": False, "required": True},
            {"key": "access_token", "label": "Admin API Access Token", "placeholder": "shpat_...", "secret": True, "required": False},
            {"key": "client_id", "label": "OAuth Client ID (if not using Admin Token)", "placeholder": "Optional if Admin Token provided", "secret": False, "required": False},
            {"key": "client_secret", "label": "OAuth Client Secret", "placeholder": "Optional if Admin Token provided", "secret": True, "required": False},
        ],
    },
    "XERO": {
        "auth_mode": "CUSTOM_OAUTH2",
        "title": "Connect Xero Accounting",
        "subtitle": "Provide your Xero Developer App OAuth 2.0 Client ID & Client Secret to authorize Xero access.",
        "fields": [
            {"key": "client_id", "label": "Xero Client ID", "placeholder": "Xero OAuth2 Client ID", "secret": False, "required": True},
            {"key": "client_secret", "label": "Xero Client Secret", "placeholder": "Xero OAuth2 Client Secret", "secret": True, "required": True},
        ],
    },
    "TWITTER": {
        "auth_mode": "CUSTOM_OAUTH2",
        "title": "Connect Twitter / X",
        "subtitle": "Provide your X Developer App OAuth 2.0 Client ID & Client Secret to authorize access.",
        "fields": [
            {"key": "client_id", "label": "X OAuth 2.0 Client ID", "placeholder": "Client ID", "secret": False, "required": True},
            {"key": "client_secret", "label": "X OAuth 2.0 Client Secret", "placeholder": "Client Secret", "secret": True, "required": True},
        ],
    },
}

# Verified priority action slugs per provider so the LLM always sees core
# read/list/search/report/send tools first instead of A->Z ADD/ARCHIVE tools.
PROVIDER_PRIORITY_TOOLS: dict[str, list[str]] = {
    "SLACK": [
        "SLACK_LIST_CONVERSATIONS",
        "SLACK_FETCH_CONVERSATION_HISTORY",
        "SLACK_SEARCH_MESSAGES",
        "SLACK_SEARCH_ALL",
        "SLACK_LIST_USERS",
        "SLACK_CHAT_POST_MESSAGE",
        "SLACK_SEND_MESSAGE",
    ],
    "GMAIL": [
        "GMAIL_FETCH_EMAILS",
        "GMAIL_FETCH_MESSAGE_BY_MESSAGE_ID",
        "GMAIL_LIST_THREADS",
        "GMAIL_FETCH_MESSAGE_BY_THREAD_ID",
        "GMAIL_SEND_EMAIL",
        "GMAIL_CREATE_EMAIL_DRAFT",
        "GMAIL_GET_PROFILE",
    ],
    "MICROSOFT_TEAMS": [
        "MICROSOFT_TEAMS_CHATS_GET_ALL_CHATS",
        "MICROSOFT_TEAMS_CHATS_GET_ALL_MESSAGES",
        "MICROSOFT_TEAMS_TEAMS_LIST_CHANNELS",
        "MICROSOFT_TEAMS_TEAMS_LIST_CHANNEL_MESSAGES",
        "MICROSOFT_TEAMS_LIST_MEETING_TRANSCRIPTS",
        "MICROSOFT_TEAMS_LIST_USERS",
    ],
    "DISCORD": [
        "DISCORD_LIST_MY_GUILDS",
        "DISCORD_GET_USER",
        "DISCORD_GET_GUILD",
        "DISCORD_LIST_MY_CONNECTIONS",
    ],
    "WHATSAPP": [
        "WHATSAPP_LIST_BUSINESS_ACCOUNTS",
        "WHATSAPP_GET_BUSINESS_ACCOUNT_DETAILS",
        "WHATSAPP_SEND_MESSAGE",
        "WHATSAPP_LIST_GROUPS",
        "WHATSAPP_LIST_FLOWS",
        "WHATSAPP_GET_ACCOUNT_NUMBER",
    ],
    "GITHUB": [
        "GITHUB_GET_THE_AUTHENTICATED_USER",
        "GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER",
        "GITHUB_ISSUES_LIST_FOR_AUTHENTICATED_USER",
        "GITHUB_LIST_PULL_REQUESTS",
        "GITHUB_ISSUES_LIST",
        "GITHUB_GET_A_REPOSITORY",
        "GITHUB_CREATE_AN_ISSUE",
    ],
    "JIRA": [
        "JIRA_SEARCH_ISSUES",
        "JIRA_LIST_BOARDS",
        "JIRA_FETCH_BULK_ISSUES",
        "JIRA_LIST_ISSUE_COMMENTS",
        "JIRA_FIND_USERS",
        "JIRA_CREATE_ISSUE",
    ],
    "ASANA": [
        "ASANA_SEARCH_TASKS_IN_WORKSPACE",
        "ASANA_GET_TASKS_FROM_A_PROJECT",
        "ASANA_GET_TASKS_FOR_USER_TASK_LIST",
        "ASANA_GET_PROJECTS_FOR_TEAM",
        "ASANA_GET_USER",
        "ASANA_CREATE_A_TASK",
    ],
    "TRELLO": [
        "TRELLO_GET_MEMBERS_BOARDS_BY_ID_MEMBER",
        "TRELLO_GET_BOARDS_LISTS_BY_ID_BOARD",
        "TRELLO_GET_BOARDS_CARDS_BY_ID_BOARD",
        "TRELLO_GET_SEARCH",
        "TRELLO_ADD_CARDS",
    ],
    "LINEAR": [
        "LINEAR_LIST_LINEAR_ISSUES",
        "LINEAR_SEARCH_ISSUES",
        "LINEAR_LIST_LINEAR_TEAMS",
        "LINEAR_LIST_LINEAR_CYCLES",
        "LINEAR_LIST_LINEAR_USERS",
        "LINEAR_CREATE_LINEAR_ISSUE",
    ],
    "NOTION": [
        "NOTION_SEARCH_NOTION_PAGE",
        "NOTION_FETCH_DATABASE",
        "NOTION_QUERY_DATABASE",
        "NOTION_QUERY_DATABASE_WITH_FILTER",
        "NOTION_FETCH_DATA",
        "NOTION_FETCH_ALL_BLOCK_CONTENTS",
        "NOTION_CREATE_NOTION_PAGE",
    ],
    "GOOGLE_CALENDAR": [
        "GOOGLECALENDAR_FIND_EVENT",
        "GOOGLECALENDAR_EVENTS_LIST",
        "GOOGLECALENDAR_LIST_CALENDARS",
        "GOOGLECALENDAR_FIND_FREE_SLOTS",
        "GOOGLECALENDAR_FREE_BUSY_QUERY",
        "GOOGLECALENDAR_CREATE_EVENT",
    ],
    "CALENDLY": [
        "CALENDLY_GET_CURRENT_USER",
        "CALENDLY_LIST_EVENTS",
        "CALENDLY_LIST_EVENT_TYPES",
        "CALENDLY_LIST_EVENT_INVITEES",
        "CALENDLY_LIST_EVENT_TYPE_AVAILABLE_TIMES",
    ],
    "AIRTABLE": [
        "AIRTABLE_LIST_BASES",
        "AIRTABLE_GET_BASE_SCHEMA",
        "AIRTABLE_LIST_RECORDS",
        "AIRTABLE_GET_RECORD",
        "AIRTABLE_CREATE_RECORD",
        "AIRTABLE_GET_USER_INFO",
    ],
    "SALESFORCE": [
        "SALESFORCE_EXECUTE_SOQL_QUERY",
        "SALESFORCE_EXECUTE_SOSL_SEARCH",
        "SALESFORCE_GET_ACCOUNT",
        "SALESFORCE_GET_ALL_CUSTOM_OBJECTS",
        "SALESFORCE_CREATE_LEAD",
        "SALESFORCE_CREATE_CONTACT",
    ],
    "HUBSPOT": [
        "HUBSPOT_LIST_DEALS",
        "HUBSPOT_LIST_CONTACTS",
        "HUBSPOT_LIST_COMPANIES",
        "HUBSPOT_LIST_CONVERSATION_THREADS",
        "HUBSPOT_BATCH_READ_COMPANIES_BY_PROPERTIES",
    ],
    "ZENDESK": [
        "ZENDESK_GET_REQUESTS_SEARCH",
        "ZENDESK_GET_TICKETS_COUNT",
        "ZENDESK_GET_TICKETS_METRICS",
        "ZENDESK_GET_SEARCH_EXPORT",
        "ZENDESK_GET_ALL_ZENDESK_ORGANIZATIONS",
        "ZENDESK_AUTOCOMPLETE_USERS",
    ],
    "INTERCOM": [
        "INTERCOM_LIST_CONVERSATIONS",
        "INTERCOM_GET_CONVERSATION",
        "INTERCOM_SEARCH_CONVERSATIONS",
        "INTERCOM_LIST_CONTACTS",
        "INTERCOM_SEARCH_CONTACTS",
        "INTERCOM_SEARCH_TICKETS",
    ],
    "INSTAGRAM": [
        "INSTAGRAM_GET_USER_INFO",
        "INSTAGRAM_GET_USER_MEDIA",
        "INSTAGRAM_GET_USER_INSIGHTS",
        "INSTAGRAM_LIST_ALL_CONVERSATIONS",
        "INSTAGRAM_LIST_ALL_MESSAGES",
        "INSTAGRAM_GET_IG_MEDIA_COMMENTS",
    ],
    "TWITTER": [
        "TWITTER_RECENT_SEARCH",
        "TWITTER_SEARCH_USERS",
        "TWITTER_GET_USER_BY_ID",
        "TWITTER_FULL_ARCHIVE_SEARCH",
        "TWITTER_BOOKMARKS_BY_USER",
    ],
    "GOOGLEDRIVE": [
        "GOOGLEDRIVE_FIND_FILE",
        "GOOGLEDRIVE_LIST_FILES",
        "GOOGLEDRIVE_FIND_FOLDER",
        "GOOGLEDRIVE_BATCH_GET_SPREADSHEET_VALUES",
        "GOOGLEDRIVE_GET_ABOUT",
    ],
    "DROPBOX": [
        "DROPBOX_FILES_SEARCH",
        "DROPBOX_LIST_FOLDERS",
        "DROPBOX_SEARCH_FILE_OR_FOLDER",
        "DROPBOX_GET_ABOUT_ME",
    ],
    "STRIPE": [
        "STRIPE_LIST_INVOICES",
        "STRIPE_LIST_CUSTOMERS",
        "STRIPE_LIST_CHARGES",
        "STRIPE_LIST_CUSTOMER_SUBSCRIPTIONS",
        "STRIPE_GET_BALANCE_HISTORY",
        "STRIPE_GET_V1_CUSTOMERS_SEARCH_CUSTOMERS",
    ],
    "QUICKBOOKS": [
        "QUICKBOOKS_GET_PROFIT_AND_LOSS_REPORT",
        "QUICKBOOKS_GET_BALANCE_SHEET_REPORT",
        "QUICKBOOKS_GET_AGED_RECEIVABLES_REPORT",
        "QUICKBOOKS_LIST_INVOICES",
        "QUICKBOOKS_QUERY_CUSTOMERS",
        "QUICKBOOKS_QUERY_VENDORS",
        "QUICKBOOKS_QUERY_ACCOUNTS",
    ],
    "XERO": [
        "XERO_LIST_INVOICES",
        "XERO_GET_CONTACTS",
        "XERO_GET_BALANCE_SHEET_REPORT",
        "XERO_GET_BANK_SUMMARY_REPORT",
        "XERO_LIST_ITEMS",
        "XERO_LIST_QUOTES",
    ],
    "RAZORPAY": [
        "RAZORPAY_FETCH_ALL_PAYMENTS",
        "RAZORPAY_FETCH_ALL_INVOICES",
        "RAZORPAY_FETCH_ORDERS",
        "RAZORPAY_FETCH_REFUNDS",
        "RAZORPAY_LIST_DISPUTES",
        "RAZORPAY_FETCH_ALL_CUSTOMERS",
    ],
    "SHOPIFY": [
        "SHOPIFY_GET_ORDER_LIST",
        "SHOPIFY_GET_ORDERS_WITH_FILTERS",
        "SHOPIFY_COUNT_ORDER",
        "SHOPIFY_COUNT_PRODUCTS",
        "SHOPIFY_GET_CUSTOMERS_SEARCH",
        "SHOPIFY_GET_ORDER",
    ],
    "ZOOM": [
        "ZOOM_LIST_MEETINGS",
        "ZOOM_GET_A_MEETING",
        "ZOOM_GET_A_MEETING_SUMMARY",
        "ZOOM_LIST_MEETING_NOTES",
        "ZOOM_GET_DAILY_USAGE_REPORT",
        "ZOOM_LIST_USERS",
    ],
}

_TOOLS_CACHE_TTL_S = 3600
_TOOLS_CACHE: dict[str, tuple[float, list[dict]]] = {}


def canonicalize_provider_name(tool_name: str) -> str:
    """Convert a Composio toolkit slug or uppercase name to our canonical key."""
    upper = (tool_name or "").strip().upper()
    return REVERSE_SLUG_MAPPINGS.get(upper, upper)


def rank_provider_tools(provider: str, tools: list[dict], query: str = "") -> list[dict]:
    """Order a provider's tools with curated read/search/action tools & query matches first."""
    p = canonicalize_provider_name(provider)
    priority_list = PROVIDER_PRIORITY_TOOLS.get(p, [])
    priority_idx = {name.upper(): i for i, name in enumerate(priority_list)}

    q_tokens = {
        tok for tok in re.findall(r"[a-z0-9]{3,}", (query or "").lower())
        if tok not in {"what", "when", "where", "show", "give", "tell", "list", "get", "find", "from", "with", "have", "this", "that", "your", "our", "are", "the", "for", "and", "how", "many", "much"}
    }

    def _score(tool: dict) -> tuple[int, int, int, int, str]:
        name = (tool.get("name") or "").upper()
        desc = (tool.get("description") or "").lower()
        name_lower = name.lower()

        # 0: Exact curated priority tool
        if name in priority_idx:
            prio_bucket = 0
            prio_order = priority_idx[name]
        else:
            prio_bucket = 1
            prio_order = 999

        # Query token overlap
        hits = sum(1 for tok in q_tokens if tok in name_lower or tok in desc) if q_tokens else 0

        # Read/search/list bias vs destructive/admin operations
        is_destructive = any(b in name for b in ("_DELETE", "_REMOVE", "_ARCHIVE", "_CANCEL", "_ABORT", "_DISABLE", "_DEACTIVATE", "DELETE_"))
        is_read = any(r in name for r in ("_LIST", "_GET", "_FETCH", "_SEARCH", "_FIND", "_QUERY", "_COUNT", "_READ", "LIST_", "GET_", "FETCH_", "SEARCH_", "FIND_"))

        destructive_penalty = 1 if is_destructive else 0
        read_rank = 0 if is_read else 1

        return (
            destructive_penalty,
            prio_bucket,
            -hits,
            prio_order if prio_bucket == 0 else read_rank,
            name,
        )

    return sorted(tools, key=_score)


def _default_callback_url() -> str:
    settings = get_settings()
    if settings.composio_redirect_url:
        return settings.composio_redirect_url
    frontend = (settings.frontend_url or "").rstrip("/")
    if frontend:
        return f"{frontend}/api/v1/integrations/callback"
    return "http://localhost:8001/api/v1/integrations/callback"


class ComposioGateway:
    """Gateway to the Composio managed integration platform.

    Handles OAuth connection initiation, action execution, and connection
    management for all Composio-supported tools. Gracefully degrades
    when COMPOSIO_API_KEY is not configured.
    """

    def __init__(self) -> None:
        self._settings = get_settings()
        self._toolset: Any | None = None
        self.last_connect_error: str | None = None

    @property
    def _is_configured(self) -> bool:
        return bool(self._settings.composio_api_key)

    def _get_toolset(self) -> Any:
        """Lazily initialize the Composio client."""
        if self._toolset is None:
            try:
                from composio import Composio
                self._toolset = Composio(api_key=self._settings.composio_api_key)
            except ImportError:
                logger.error("composio package is not installed. Run: pip install composio")
                raise
        return self._toolset

    def _connect_tool_sync(
        self,
        org_id: str,
        tool_name: str,
        user_id: str,
        redirect_url: str | None = None,
        config: dict[str, Any] | None = None,
    ) -> str:
        client = self._get_toolset()
        _ = user_id  # Reserved for per-user scoping; entity ID is org_id.
        cfg_data = config or {}

        base = redirect_url or _default_callback_url()
        sep = "&" if "?" in base else "?"
        callback = f"{base}{sep}entity_id={org_id}"

        provider_key = canonicalize_provider_name(tool_name)
        toolkit_slug = SLUG_MAPPINGS.get(provider_key, provider_key.lower())

        # Fetch all existing auth configs (default limit without arg truncates at 10-20!).
        auth_configs = client.auth_configs.list(limit=100)
        target_config = None
        for ac in getattr(auth_configs, "items", []) or []:
            if ac.toolkit and ac.toolkit.slug.lower() == toolkit_slug.lower():
                target_config = ac
                break

        if not target_config:
            tk = client.toolkits.get(toolkit_slug)
            managed = getattr(tk, "composio_managed_auth_schemes", None) or []
            client_id = str(cfg_data.get("client_id") or "").strip()
            client_secret = str(cfg_data.get("client_secret") or "").strip()

            if client_id and client_secret:
                target_config = client.auth_configs.create(
                    toolkit=toolkit_slug,
                    options={
                        "type": "use_custom_auth",
                        "auth_scheme": "OAUTH2",
                        "credentials": {
                            "client_id": client_id,
                            "client_secret": client_secret,
                        },
                    },
                )
            elif managed:
                target_config = client.auth_configs.create(
                    toolkit=toolkit_slug,
                    options={"type": "use_composio_managed_auth"},
                )
            else:
                meta = TOOLKITS_REQUIRING_CREDENTIALS.get(provider_key)
                if meta:
                    self.last_connect_error = f"CREDENTIALS_REQUIRED:{provider_key}:{meta['subtitle']}"
                else:
                    self.last_connect_error = f"{provider_key} requires custom OAuth client credentials in Composio."
                return ""

        auth_config_id = target_config.id

        link_kwargs: dict[str, Any] = {
            "user_id": org_id,
            "auth_config_id": auth_config_id,
            "callback_url": callback,
            "allow_multiple": True,
        }
        subdomain = str(cfg_data.get("subdomain") or "").strip()
        if subdomain:
            # Passed through for toolkits like Shopify/Zendesk when provided in connect config
            link_kwargs["config"] = {"subdomain": subdomain}

        try:
            connection_request = client.connected_accounts.link(**link_kwargs)
        except TypeError:
            # Older/newer SDK signatures may not accept `config` keyword on link()
            link_kwargs.pop("config", None)
            connection_request = client.connected_accounts.link(**link_kwargs)

        url = getattr(connection_request, "redirect_url", "") or ""
        logger.info(
            "Composio OAuth initiated for tool=%s slug=%s org=%s → redirect=%s",
            provider_key, toolkit_slug, org_id, url[:80] if url else "(none)",
        )
        return url

    async def connect_tool(
        self,
        org_id: str,
        tool_name: str,
        user_id: str,
        redirect_url: str | None = None,
        config: dict[str, Any] | None = None,
    ) -> str:
        """Initiate an OAuth connection for a tool.

        Returns the OAuth redirect URL the user should be sent to,
        or an empty string if Composio is not configured or fails.
        """
        self.last_connect_error = None
        if not self._is_configured:
            logger.warning("Composio not configured — cannot connect tool %s", tool_name)
            return ""

        try:
            return await asyncio.to_thread(
                self._connect_tool_sync,
                org_id,
                tool_name,
                user_id,
                redirect_url,
                config,
            )
        except Exception as exc:
            self.last_connect_error = str(exc)
            logger.error("Composio connect_tool failed for %s: %s", tool_name, exc, exc_info=True)
            return ""

    async def execute_action(
        self,
        org_id: str,
        tool_name: str,
        action: str,
        params: dict,
    ) -> dict:
        """Execute an action on a connected tool."""
        if not self._is_configured:
            return {"error": "Composio not configured"}

        try:
            client = self._get_toolset()
            result = await asyncio.to_thread(
                client.tools.execute,
                slug=action,
                arguments=params,
                user_id=org_id,
                dangerously_skip_version_check=True,
            )

            successful = getattr(result, "successful", None)
            if successful is None and isinstance(result, dict):
                successful = result.get("successful")

            data = getattr(result, "data", None)
            if data is None and isinstance(result, dict):
                data = result.get("data")

            error = getattr(result, "error", None)
            if error is None and isinstance(result, dict):
                error = result.get("error")

            if successful:
                return {"tool_name": tool_name, "result": data, "error": None}
            return {"tool_name": tool_name, "result": None, "error": error or "Tool execution failed"}

        except Exception as exc:
            logger.error(
                "Composio execute_action failed: tool=%s action=%s error=%s",
                tool_name, action, exc,
                exc_info=True,
            )
            return {"tool_name": tool_name, "result": None, "error": str(exc)}

    async def list_connections(self, org_id: str) -> list[dict]:
        """List all active connections for an organization."""
        if not self._is_configured:
            return []

        try:
            client = self._get_toolset()
            connections = await asyncio.to_thread(
                client.connected_accounts.list,
                user_ids=[org_id],
            )
            return [
                {
                    "tool_name": canonicalize_provider_name(item.toolkit.slug) if item.toolkit else "UNKNOWN",
                    "status": item.status.upper(),
                    "connected_at": item.created_at,
                    "connection_id": item.id,
                }
                for item in connections.items
            ]
        except Exception as exc:
            logger.error("Composio list_connections failed: %s", exc, exc_info=True)
            return []

    async def disconnect_connection(self, connection_id: str) -> bool:
        """Disconnect a Composio connection by ID."""
        if not self._is_configured:
            return False

        try:
            client = self._get_toolset()
            await asyncio.to_thread(client.connected_accounts.delete, connection_id)
            return True
        except Exception as exc:
            logger.error("Composio disconnect_connection failed for %s: %s", connection_id, exc, exc_info=True)
            return False

    async def get_connection_info(self, connection_id: str) -> dict | None:
        """Fetch connection details from Composio by connection ID."""
        if not self._is_configured:
            return None
        try:
            client = self._get_toolset()
            item = await asyncio.to_thread(client.connected_accounts.get, connection_id)
            raw_slug = item.toolkit.slug if item.toolkit else "UNKNOWN"
            return {
                "connection_id": item.id,
                "tool_name": canonicalize_provider_name(raw_slug),
                "entity_id": item.user_id,
                "status": item.status.upper(),
            }
        except Exception as exc:
            logger.error("Composio get_connection_info failed for %s: %s", connection_id, exc)
            return None

    async def get_available_actions(self, tool_name: str, query: str = "") -> list[dict]:
        """Get prioritized available actions for a given provider (cached)."""
        if not self._is_configured:
            return []

        provider_key = canonicalize_provider_name(tool_name)
        now = time.monotonic()
        cached = _TOOLS_CACHE.get(provider_key)
        if cached and (now - cached[0]) < _TOOLS_CACHE_TTL_S:
            return rank_provider_tools(provider_key, cached[1], query=query)

        try:
            client = self._get_toolset()
            toolkit_slug = SLUG_MAPPINGS.get(provider_key, provider_key.lower())
            # Always request high limit so READ/LIST/SEARCH tools aren't cut off at index 20!
            actions = await asyncio.to_thread(
                client.tools.get,
                user_id="dummy",
                toolkits=[toolkit_slug],
                limit=1000,
            )

            parsed = [
                {
                    "name": a["function"]["name"],
                    "display_name": a["function"]["name"],
                    "description": a["function"].get("description", ""),
                    "parameters": a["function"].get("parameters", {}),
                }
                for a in actions
                if isinstance(a, dict) and "function" in a
            ]
            if parsed:
                _TOOLS_CACHE[provider_key] = (now, parsed)
            return rank_provider_tools(provider_key, parsed, query=query)
        except Exception as exc:
            logger.error("Composio get_available_actions failed for %s: %s", tool_name, exc)
            return []

    async def get_tools_for_entity(self, org_id: str) -> dict[str, list[dict]]:
        """Get all connected tools and their available actions for an org."""
        if not self._is_configured:
            return {}

        connections = await self.list_connections(org_id)
        tools: dict[str, list[dict]] = {}

        for conn in connections:
            tool_name = conn.get("tool_name", "")
            if not tool_name or conn.get("status") != "ACTIVE":
                continue
            actions = await self.get_available_actions(tool_name)
            if actions:
                tools[tool_name] = actions

        return tools


# Singleton instance — import from here
composio_gateway = ComposioGateway()
