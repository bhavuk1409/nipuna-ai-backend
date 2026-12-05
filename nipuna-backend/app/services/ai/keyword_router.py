"""Deterministic route classifier for the chat pipeline.

Goal: skip the LLM call entirely for queries we can classify in <5ms,
so the first-token latency stays under the user's perception of
"snappy." Falls back to ``unknown`` for ambiguous queries, which the
graph then routes through the full LLM-based reasoning path.

Five classes:
- ``direct_answer``   — chit-chat, definitions, greetings. No tools.
- ``single_tool``     — one obvious tool needed.
- ``multi_tool``      — conjunction-driven ("and", "then", "also") or
                        multiple entities mentioned.
- ``rag_only``        — knowledge-base question, no live data needed.
- ``clarify_first``   — ambiguous; surface a templated clarifying
                        question and skip the LLM.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

Route = Literal[
    "direct_answer",
    "single_tool",
    "multi_tool",
    "rag_only",
    "web_search",
    "doc_gen",
    "clarify_first",
    "unknown",
]


@dataclass
class Classification:
    route: Route
    """The deterministic class."""
    reason: str
    """Human-readable reason — for the eval harness and for offline tuning."""


# Patterns that strongly suggest "no tool needed" — definitions, chit-chat.
_DIRECT_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*(hi|hello|hey|thanks|thank you|thx|ty)\b", re.IGNORECASE),
    re.compile(r"^\s*what('?| i)s\s+(a|an|the)\s+\w+", re.IGNORECASE),
    re.compile(r"^\s*define\s+\w+", re.IGNORECASE),
    re.compile(r"^\s*explain\s+(what|how|why)\s+\w+", re.IGNORECASE),
    re.compile(r"^\s*who\s+(are|is)\s+(you|nipuna)", re.IGNORECASE),
    re.compile(r"^\s*can\s+you\s+help\b", re.IGNORECASE),
)

# Patterns that strongly suggest "knowledge base, no live data".
_RAG_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(policy|handbook|sop|standard operating procedure|guideline|runbook|documentation|doc)\b", re.IGNORECASE),
    re.compile(r"\baccording to (our|the) (manual|docs|handbook|policy)\b", re.IGNORECASE),
    re.compile(r"\bin (our|the) (handbook|docs|documentation)\b", re.IGNORECASE),
)

# Patterns that strongly suggest "live internet search or URL fetch needed".
_WEB_SEARCH_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\b(search\s+(the\s+)?(web|internet|online)|web\s+search|internet\s+search|search\s+google|google\s+for\s+|look\s+up\s+online|check\s+online|find\s+online)\b", re.IGNORECASE),
    re.compile(r"\b(latest|current|today'?s|recent|live|real[- ]?time)\s+(?:\w+\s+){0,2}(news|price|prices|rate|rates|exchange\s+rate|stock|weather|update|updates|version|release|ceo|rules?|laws?|tax|gst|repo\s+rate|score|scores)\b", re.IGNORECASE),
    re.compile(r"\b(weather\s+in|stock\s+price|share\s+price|exchange\s+rate|usd\s+to\s+inr|eur\s+to\s+inr|bitcoin\s+price|who\s+is\s+the\s+(current\s+|new\s+)?(ceo|president|prime\s+minister)\s+of)\b", re.IGNORECASE),
    re.compile(r"https?://\S+", re.IGNORECASE),
)

# Patterns that strongly suggest generating a downloadable PDF, DOCX, or report.
_DOC_GEN_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"\b(create|generate|make|build|draft|export|prepare|write)\b.{0,40}\b(pdf|docx|word\s+doc(?:ument)?|report|whitepaper|proposal|memo)\b",
        re.IGNORECASE,
    ),
    re.compile(r"\b(as\s+a\s+(pdf|docx|word\s+doc|report)|downloadable\s+(pdf|report|doc))\b", re.IGNORECASE),
)

# Patterns that strongly suggest "ambiguous, ask first".
_CLARIFY_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"^\s*help\b", re.IGNORECASE),
    re.compile(r"^\s*what('?| i)s\s+(my|our|the)\b", re.IGNORECASE),  # "what is my…" needs entity
    re.compile(r"^\s*show\s+me\s+everything\b", re.IGNORECASE),
    re.compile(r"^\s*analy[sz]e\s*$", re.IGNORECASE),
)

# Conjunctions / multi-step markers.
_MULTI_CONJUNCTIONS: tuple[str, ...] = (
    " and ",
    " then ",
    " also ",
    " plus ",
    " as well as ",
    " after that ",
    " additionally ",
    ", then ",
)

# Provider & domain entity hints — cover all 30 supported integrations so
# single-tool and multi-tool routing work across the entire stack.
_PROVIDER_HINTS: tuple[str, ...] = (
    # Native Indian ERP / Compliance
    "tally",
    "gst",
    "gstn",
    "gstin",
    "gstr",
    "taxpayer",
    "filing",
    "ledger",
    "ledgers",
    "voucher",
    "vouchers",
    "trial balance",
    "chart of accounts",
    "stock",
    "stock item",
    "godown",
    "closing balance",
    "balance",
    "balances",
    "sales",
    "purchase",
    "purchases",
    "vendor",
    "vendors",
    "supplier",
    "suppliers",
    "account",
    "accounts",
    "company",
    "companies",
    "report",
    "reports",
    "transaction",
    "transactions",
    "bank",
    "cash",
    "outstanding",
    "receivable",
    "receivables",
    "payable",
    "payables",
    "bills",
    "cash flow",
    "cashflow",
    "expense",
    "expenses",
    "revenue",
    "profit",
    "loss",
    "balance sheet",
    "pnl",
    "p&l",
    "tax",
    "invoice",
    "invoices",
    # Communication & Collaboration
    "slack",
    "channel",
    "channels",
    "gmail",
    "email",
    "emails",
    "inbox",
    "microsoft teams",
    "teams",
    "discord",
    "guild",
    "whatsapp",
    "message",
    "messages",
    # Project & Developer Tools
    "github",
    "repo",
    "repository",
    "pull request",
    "jira",
    "sprint",
    "asana",
    "trello",
    "board",
    "boards",
    "card",
    "cards",
    "linear",
    "issue",
    "issues",
    "ticket",
    "tickets",
    "task",
    "tasks",
    # Knowledge & Productivity
    "notion",
    "page",
    "pages",
    "database",
    "calendar",
    "google calendar",
    "event",
    "events",
    "schedule",
    "calendly",
    "airtable",
    # CRM & Marketing
    "salesforce",
    "hubspot",
    "crm",
    "deal",
    "deals",
    "lead",
    "leads",
    "customer",
    "customers",
    "contact",
    "contacts",
    "zendesk",
    "intercom",
    "instagram",
    "twitter",
    "tweet",
    "tweets",
    # Storage
    "google drive",
    "drive",
    "dropbox",
    "folder",
    "folders",
    "file",
    "files",
    "spreadsheet",
    "sheet",
    "sheets",
    # Finance & Payments & E-commerce & Meetings
    "stripe",
    "subscription",
    "subscriptions",
    "quickbooks",
    "xero",
    "razorpay",
    "payment",
    "payments",
    "payout",
    "refund",
    "refunds",
    "settlement",
    "shopify",
    "order",
    "orders",
    "product",
    "products",
    "inventory",
    "zoom",
    "meeting",
    "meetings",
    "transcript",
    # Platform concepts
    "workflow",
    "alert",
    "alerts",
    "agent",
    "integration",
    "integrations",
    "connected",
)


def _has_multi_conjunction(query: str) -> bool:
    q_lower = " " + query.lower() + " "
    for marker in _MULTI_CONJUNCTIONS:
        if marker in q_lower:
            return True
    return False


def _provider_hint_count(query: str) -> int:
    q_lower = query.lower()
    return sum(
        1
        for hint in _PROVIDER_HINTS
        if re.search(rf"\b{re.escape(hint)}\b", q_lower)
    )


def classify(query: str) -> Classification:
    """Return a deterministic route for the given user query.

    The function is total: every input returns a Classification. For
    ambiguous queries it returns ``unknown`` and the graph falls
    through to the full LLM-based path.
    """
    if not query or not query.strip():
        return Classification("clarify_first", "empty query")

    q = query.strip()
    has_conj = _has_multi_conjunction(q)
    hint_count = _provider_hint_count(q)

    # Document / PDF / report generation requests must load create_document.
    if hint_count == 0:
        for pat in _DOC_GEN_PATTERNS:
            if pat.search(q):
                return Classification("doc_gen", f"matched doc_gen pattern: {pat.pattern!r}")

    # Live internet / URL queries must bypass direct_answer so web_search tools load.
    for pat in _WEB_SEARCH_PATTERNS:
        if pat.search(q):
            return Classification("web_search", f"matched web search pattern: {pat.pattern!r}")

    # Pure greetings / definition questions go direct unless the user is asking
    # us to perform a tool/data check (e.g. "hey am i connected to gmail",
    # "Can you help check my Stripe invoices?").
    for idx, pat in enumerate(_DIRECT_PATTERNS):
        if pat.search(q):
            # idx 0 = greeting ("hi", "hey", ...), idx 3 = "explain ...", idx 5 = "can you help..."
            if idx in (0, 3, 5) and hint_count > 0:
                break
            if idx == 0 and len(q.split()) > 4:
                continue
            return Classification("direct_answer", f"matched direct pattern: {pat.pattern!r}")

    for pat in _RAG_PATTERNS:
        if pat.search(q):
            return Classification("rag_only", f"matched rag pattern: {pat.pattern!r}")

    # Never short-circuit to clarify_first when the user already named a provider
    # or business entity (e.g. "What is my Stripe balance?").
    if hint_count == 0:
        for pat in _CLARIFY_PATTERNS:
            if pat.search(q):
                return Classification("clarify_first", f"matched clarify pattern: {pat.pattern!r}")

    # If we have a conjunction AND a provider hint, it's multi-tool.
    if has_conj and hint_count >= 1:
        return Classification("multi_tool", f"conjunction + {hint_count} provider hint(s)")

    if hint_count >= 2:
        return Classification("multi_tool", f"{hint_count} provider hint(s) without conjunction")

    if hint_count == 1:
        return Classification("single_tool", "1 provider hint, no conjunction")

    # Long, free-form query with no markers — let the LLM figure it out.
    if len(q) < 12:
        return Classification("clarify_first", "very short, no markers")

    return Classification("unknown", "no signal — fall through to LLM")


__all__ = ["Classification", "Route", "classify"]
