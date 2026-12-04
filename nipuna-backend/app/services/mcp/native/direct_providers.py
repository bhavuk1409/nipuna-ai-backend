"""Direct API connectors for integrations supporting API key / Admin token auth.

Used when an org connects Razorpay (Key ID + Key Secret) or Shopify
(Store subdomain + Admin API Access Token) directly without requiring a
custom Composio OAuth app.
"""

from __future__ import annotations

import logging
import re
from typing import Any

import httpx

logger = logging.getLogger(__name__)
_TIMEOUT = 20.0


def _clean_shopify_subdomain(raw: str) -> str:
    s = (raw or "").strip().lower()
    s = re.sub(r"^https?://", "", s)
    s = s.split("/")[0]
    if s.endswith(".myshopify.com"):
        s = s[: -len(".myshopify.com")]
    return s.strip(".")


async def validate_razorpay_credentials(key_id: str, key_secret: str) -> tuple[bool, str | None]:
    """Verify Razorpay API Key ID & Secret via a minimal read request."""
    kid = (key_id or "").strip()
    ksec = (key_secret or "").strip()
    if not kid or not ksec:
        return False, "Both Razorpay Key ID and Key Secret are required."

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                "https://api.razorpay.com/v1/payments",
                params={"count": 1},
                auth=(kid, ksec),
            )
            if resp.status_code == 200:
                return True, None
            detail = resp.text[:300]
            try:
                err_json = resp.json()
                detail = err_json.get("error", {}).get("description") or detail
            except Exception:
                pass
            return False, f"Razorpay rejected credentials (HTTP {resp.status_code}): {detail}"
    except httpx.HTTPError as exc:
        return False, f"Could not reach Razorpay API: {exc}"


async def validate_shopify_credentials(subdomain: str, access_token: str) -> tuple[bool, str | None]:
    """Verify Shopify store subdomain + Admin API access token."""
    sub = _clean_shopify_subdomain(subdomain)
    tok = (access_token or "").strip()
    if not sub or not tok:
        return False, "Both Shopify store subdomain and Admin API Access Token are required."
    if not re.fullmatch(r"[a-z0-9-]+", sub):
        return False, "Invalid Shopify store subdomain."

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                f"https://{sub}.myshopify.com/admin/api/2024-10/shop.json",
                headers={"X-Shopify-Access-Token": tok},
            )
            if resp.status_code == 200:
                return True, None
            return False, f"Shopify rejected credentials (HTTP {resp.status_code}): {resp.text[:300]}"
    except httpx.HTTPError as exc:
        return False, f"Could not reach Shopify store '{sub}.myshopify.com': {exc}"


async def execute_razorpay_action(action: str, params: dict[str, Any], creds: dict[str, Any]) -> dict:
    """Execute a Razorpay action using stored API Key credentials."""
    key_id = str(creds.get("key_id") or "").strip()
    key_secret = str(creds.get("key_secret") or "").strip()
    if not key_id or not key_secret:
        return {"tool_name": "RAZORPAY", "result": None, "error": "Razorpay credentials missing."}

    act = (action or "").upper()
    query_params = {k: v for k, v in (params or {}).items() if v is not None}

    endpoint_map: dict[str, str] = {
        "RAZORPAY_FETCH_ALL_PAYMENTS": "payments",
        "RAZORPAY_FETCH_ALL_INVOICES": "invoices",
        "RAZORPAY_FETCH_ORDERS": "orders",
        "RAZORPAY_FETCH_REFUNDS": "refunds",
        "RAZORPAY_LIST_DISPUTES": "disputes",
        "RAZORPAY_FETCH_ALL_CUSTOMERS": "customers",
        "RAZORPAY_LIST_ITEMS": "items",
        "RAZORPAY_LIST_SETTLEMENTS": "settlements",
    }

    path = endpoint_map.get(act)
    if not path:
        if act == "RAZORPAY_FETCH_ORDERS_BY_ID" and query_params.get("order_id"):
            oid = str(query_params.pop("order_id")).strip()
            if not re.fullmatch(r"[A-Za-z0-9_-]+", oid):
                return {"tool_name": "RAZORPAY", "result": None, "error": "Invalid Razorpay order_id format."}
            path = f"orders/{oid}"
        elif "PAYMENT" in act:
            path = "payments"
        elif "INVOICE" in act:
            path = "invoices"
        elif "ORDER" in act:
            path = "orders"
        elif "REFUND" in act:
            path = "refunds"
        elif "DISPUTE" in act:
            path = "disputes"
        elif "CUSTOMER" in act:
            path = "customers"
        else:
            return {"tool_name": "RAZORPAY", "result": None, "error": f"Action '{action}' is not supported via direct API key mode."}

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                f"https://api.razorpay.com/v1/{path}",
                params=query_params or {"count": 20},
                auth=(key_id, key_secret),
            )
            resp.raise_for_status()
            return {"tool_name": "RAZORPAY", "result": resp.json(), "error": None}
    except httpx.HTTPStatusError as exc:
        return {"tool_name": "RAZORPAY", "result": None, "error": f"Razorpay API error ({exc.response.status_code}): {exc.response.text[:400]}"}
    except httpx.HTTPError as exc:
        return {"tool_name": "RAZORPAY", "result": None, "error": f"Razorpay connection error: {exc}"}


async def execute_shopify_action(action: str, params: dict[str, Any], creds: dict[str, Any]) -> dict:
    """Execute a Shopify Admin API read action using stored token credentials."""
    sub = _clean_shopify_subdomain(str(creds.get("subdomain") or ""))
    tok = str(creds.get("access_token") or "").strip()
    if not sub or not tok:
        return {"tool_name": "SHOPIFY", "result": None, "error": "Shopify store credentials missing."}

    act = (action or "").upper()
    query_params = {k: v for k, v in (params or {}).items() if v is not None}

    if act in ("SHOPIFY_GET_ORDER_LIST", "SHOPIFY_GET_ORDERS_WITH_FILTERS"):
        path = "orders.json"
        query_params.setdefault("status", "any")
    elif act in ("SHOPIFY_GET_ORDER", "SHOPIFY_GET_ORDERSBY_ID") and query_params.get("order_id"):
        oid = str(query_params.pop("order_id")).strip()
        if not re.fullmatch(r"[A-Za-z0-9_-]+", oid):
            return {"tool_name": "SHOPIFY", "result": None, "error": "Invalid Shopify order_id format."}
        path = f"orders/{oid}.json"
    elif act == "SHOPIFY_COUNT_ORDER":
        path = "orders/count.json"
        query_params.setdefault("status", "any")
    elif act == "SHOPIFY_COUNT_PRODUCTS":
        path = "products/count.json"
    elif act == "SHOPIFY_GET_CUSTOMERS_SEARCH":
        path = "customers/search.json"
    elif act == "SHOPIFY_GET_CUSTOMERS_COUNT":
        path = "customers/count.json"
    elif "PRODUCT" in act:
        path = "products.json"
    elif "ORDER" in act:
        path = "orders.json"
        query_params.setdefault("status", "any")
    elif "CUSTOMER" in act:
        path = "customers.json"
    else:
        return {"tool_name": "SHOPIFY", "result": None, "error": f"Action '{action}' is not supported via direct Admin API mode."}

    try:
        async with httpx.AsyncClient(timeout=_TIMEOUT) as client:
            resp = await client.get(
                f"https://{sub}.myshopify.com/admin/api/2024-10/{path}",
                params=query_params or {"limit": 20},
                headers={"X-Shopify-Access-Token": tok},
            )
            resp.raise_for_status()
            return {"tool_name": "SHOPIFY", "result": resp.json(), "error": None}
    except httpx.HTTPStatusError as exc:
        return {"tool_name": "SHOPIFY", "result": None, "error": f"Shopify API error ({exc.response.status_code}): {exc.response.text[:400]}"}
    except httpx.HTTPError as exc:
        return {"tool_name": "SHOPIFY", "result": None, "error": f"Shopify connection error: {exc}"}
