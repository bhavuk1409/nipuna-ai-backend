import json
from datetime import datetime, timezone
from typing import Any
from uuid import UUID


from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse, FileResponse
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database import get_db
from app.dependencies import get_current_org, get_current_user
from app.models.alert import Alert
from app.models.integration import Integration
from app.models.organization import Organization
from app.models.user import User
from app.schemas.integration import (
    IntegrationConnectRequest,
    IntegrationInitializeRequest,
    IntegrationListResponse,
    IntegrationResponse,
    AvailableIntegrationResponse,
)
from app.utils.audit import log_action

from app.utils.encryption import encrypt
from app.services.mcp.composio_gateway import (
    TOOLKITS_REQUIRING_CREDENTIALS,
    canonicalize_provider_name,
)
from app.services.mcp.gateway import AVAILABLE_PROVIDERS, composio_gateway, check_tool_connectivity

router = APIRouter(prefix="/integrations", tags=["integrations"])





_DESKTOP_DIST_DEFAULTS: dict[str, tuple[str, str]] = {
    "mac": ("Nipuna Desktop-0.1.0-arm64.dmg", "application/octet-stream"),
    "win": ("Nipuna Desktop Setup 0.1.0.exe", "application/octet-stream"),
}

_DESKTOP_GITHUB_RELEASE_URLS: dict[str, str] = {
    "mac": "https://github.com/bhavuk1409/nipuna-ai-backend/releases/latest/download/Nipuna.Desktop-0.1.0-arm64.dmg",
    "win": "https://github.com/bhavuk1409/nipuna-ai-backend/releases/latest/download/Nipuna.Desktop.Setup.0.1.0.exe",
}


@router.get("/download/{os}")
async def download_desktop_app(os: str):
    """Serve or redirect to the latest Nipuna Desktop installer binary.

    If `DESKTOP_DIST_DIR` is explicitly configured and contains the file,
    it is served directly. Otherwise redirects to the latest GitHub Release
    asset (configurable via `DESKTOP_MAC_DOWNLOAD_URL` / `DESKTOP_WIN_DOWNLOAD_URL`).
    """
    import os as os_module
    from pathlib import Path

    os_key = os.lower()
    if os_key not in _DESKTOP_DIST_DEFAULTS:
        raise HTTPException(status_code=400, detail=f"Unsupported OS: '{os_key}'. Valid values: mac, win")

    filename, media_type = _DESKTOP_DIST_DEFAULTS[os_key]

    dist_dir_env = os_module.getenv("DESKTOP_DIST_DIR")
    if dist_dir_env:
        file_path = Path(dist_dir_env) / filename
        if file_path.exists():
            return FileResponse(
                path=str(file_path),
                filename=filename,
                media_type=media_type,
            )

    env_override = os_module.getenv(f"DESKTOP_{os_key.upper()}_DOWNLOAD_URL")
    release_url = (env_override or _DESKTOP_GITHUB_RELEASE_URLS[os_key]).strip()
    return RedirectResponse(url=release_url, status_code=302)

@router.get("", response_model=IntegrationListResponse)
async def list_integrations(
    org: Organization = Depends(get_current_org),
    _user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IntegrationListResponse:
    connected_result = await db.execute(
        select(func.count(Integration.id)).where(
            Integration.org_id == org.id,
            Integration.status == "connected",
        )
    )
    connected = connected_result.scalar() or 0

    pending_result = await db.execute(
        select(func.count(Integration.id)).where(
            Integration.org_id == org.id,
            Integration.status == "pending",
        )
    )
    pending = pending_result.scalar() or 0

    sync_health_result = await db.execute(
        select(func.coalesce(func.avg(Integration.sync_health), 0)).where(
            Integration.org_id == org.id,
            Integration.status == "connected",
        )
    )
    sync_health = int(sync_health_result.scalar() or 0)

    integrations_result = await db.execute(
        select(Integration).where(Integration.org_id == org.id)
    )
    integrations = [IntegrationResponse.model_validate(i) for i in integrations_result.scalars().all()]

    return IntegrationListResponse(
        connected=connected,
        pending=pending,
        sync_health=sync_health,
        integrations=integrations,
    )


@router.get("/available", response_model=list[AvailableIntegrationResponse])
async def list_available_integrations() -> list[AvailableIntegrationResponse]:
    """Return the full catalogue of supported integration providers.

    Tags (e.g. 'Popular', 'New', 'Indian Market') are metadata-only labels
    defined in AVAILABLE_PROVIDERS and never stored in the database.
    """
    from app.config import get_settings

    settings = get_settings()
    gstn_has_global_key = bool(getattr(settings, "gstn_api_key", None))

    items: list[AvailableIntegrationResponse] = []
    for provider, meta in AVAILABLE_PROVIDERS.items():
        auth_mode = "OAUTH"
        cred_fields: list[dict] = []
        cred_help: str | None = None

        if provider == "TALLY":
            auth_mode = "DESKTOP_AGENT"
        elif provider == "GSTN":
            auth_mode = "NATIVE_OR_API_KEY"
            if not gstn_has_global_key:
                cred_help = "Enter your API Setu / GSTN API Key to enable GSTIN verification and filing lookups."
                cred_fields = [
                    {
                        "key": "api_key",
                        "label": "API Setu / GSTN API Key",
                        "placeholder": "Your API Setu X-Api-Key",
                        "secret": True,
                        "required": True,
                    }
                ]
        elif provider in TOOLKITS_REQUIRING_CREDENTIALS:
            cred_spec = TOOLKITS_REQUIRING_CREDENTIALS[provider]
            auth_mode = cred_spec["auth_mode"]
            cred_fields = cred_spec["fields"]
            cred_help = cred_spec["subtitle"]

        items.append(
            AvailableIntegrationResponse(
                provider=provider,
                display_name=meta["display_name"],
                description=meta.get("description"),
                category=meta.get("category"),
                tags=meta.get("tags", []),
                auth_mode=auth_mode,
                credential_fields=cred_fields,
                credential_help=cred_help,
            )
        )
    return items


@router.get("/callback")
async def oauth_callback(
    entity_id: str | None = None,
    connection_id: str | None = None,
    connected_account_id: str | None = None,
    db: AsyncSession = Depends(get_db),
):
    """Callback from Composio after successful OAuth authorization."""
    from app.config import get_settings
    settings = get_settings()
    frontend_url = settings.frontend_url or "http://localhost:5173"
    
    conn_id = connection_id or connected_account_id
    if not conn_id:
        return RedirectResponse(url=f"{frontend_url}/dashboard/integrations?error=missing_connection_id")

    # Resolve connection details directly from Composio API
    conn_info = await composio_gateway.get_connection_info(conn_id)
    if not conn_info:
        return RedirectResponse(url=f"{frontend_url}/dashboard/integrations?error=connection_not_found")

    # Always trust Composio's authoritative entity_id for this connection.
    # Reject if a caller-supplied entity_id query param disagrees.
    conn_entity_id = conn_info.get("entity_id")
    if entity_id and conn_entity_id and str(entity_id) != str(conn_entity_id):
        return RedirectResponse(url=f"{frontend_url}/dashboard/integrations?error=entity_mismatch")
    resolved_entity_id = conn_entity_id or entity_id
    if not resolved_entity_id:
        return RedirectResponse(url=f"{frontend_url}/dashboard/integrations?error=missing_entity_id")

    try:
        org_uuid = UUID(resolved_entity_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid entity_id format")

    tool_name = canonicalize_provider_name(conn_info.get("tool_name", ""))
    if not tool_name:
        return RedirectResponse(url=f"{frontend_url}/dashboard/integrations?error=unknown_tool")

    conn_status = str(conn_info.get("status", "")).upper()
    if conn_status in {"FAILED", "EXPIRED", "ERROR"}:
        return RedirectResponse(
            url=f"{frontend_url}/dashboard/integrations?error=authorization_{conn_status.lower()}&provider={tool_name}"
        )

    # Find the integration record in our DB
    result = await db.execute(
        select(Integration).where(
            Integration.org_id == org_uuid,
            Integration.provider == tool_name,
        )
    )
    integration = result.scalar_one_or_none()
    
    if not integration:
        meta = AVAILABLE_PROVIDERS.get(tool_name, {"display_name": tool_name.capitalize(), "description": "", "category": "Other"})
        integration = Integration(
            org_id=org_uuid,
            provider=tool_name,
            display_name=meta["display_name"],
            description=meta.get("description"),
            category=meta.get("category"),
        )
        db.add(integration)
        
    integration.status = "connected"
    integration.composio_connection_id = conn_id
    integration.sync_health = 100
    integration.last_synced = datetime.now(timezone.utc)
    
    await db.commit()
    
    return RedirectResponse(url=f"{frontend_url}/dashboard/integrations?success=true&provider={tool_name}")


@router.post("/initialize", response_model=IntegrationResponse)
async def initialize_integration(
    body: IntegrationInitializeRequest,
    org: Organization = Depends(get_current_org),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IntegrationResponse:
    if body.provider not in AVAILABLE_PROVIDERS:
        raise HTTPException(status_code=400, detail="Unsupported integration provider")

    result = await db.execute(
        select(Integration).where(
            Integration.org_id == org.id,
            Integration.provider == body.provider,
        )
    )
    existing = result.scalar_one_or_none()
    if existing:
        return IntegrationResponse.model_validate(existing)

    meta = AVAILABLE_PROVIDERS[body.provider]
    integration = Integration(
        org_id=org.id,
        provider=body.provider,
        display_name=meta["display_name"],
        description=meta.get("description"),
        category=meta.get("category"),
        status="pending",
    )
    db.add(integration)
    await db.commit()
    await db.refresh(integration)
    return IntegrationResponse.model_validate(integration)


@router.post("/{integration_id}/connect")
async def connect_integration(
    integration_id: UUID,
    body: IntegrationConnectRequest,
    request: Request,
    org: Organization = Depends(get_current_org),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> Any:
    result = await db.execute(
        select(Integration).where(
            Integration.id == integration_id,
            Integration.org_id == org.id,
        )
    )
    integration = result.scalar_one_or_none()
    if not integration:
        raise HTTPException(status_code=404, detail="Integration not found")

    provider_upper = integration.provider.upper()
    cfg = body.config or {}

    # Direct API Key / Admin Token support for providers without Composio managed OAuth
    if provider_upper == "RAZORPAY" and (cfg.get("key_id") or cfg.get("key_secret")):
        from app.services.mcp.native.direct_providers import validate_razorpay_credentials

        ok, err_detail = await validate_razorpay_credentials(
            str(cfg.get("key_id") or ""),
            str(cfg.get("key_secret") or ""),
        )
        if not ok:
            raise HTTPException(status_code=400, detail=err_detail or "Invalid Razorpay credentials.")

        integration.status = "connected"
        integration.credentials_enc = encrypt(
            json.dumps({"key_id": str(cfg["key_id"]).strip(), "key_secret": str(cfg["key_secret"]).strip()})
        )
        integration.sync_health = 100
        integration.last_synced = datetime.now(timezone.utc)
        await log_action(db, org_id=org.id, user_id=user.id, action="integration_connected", metadata={"integration_id": str(integration_id), "mode": "api_key"})
        await db.commit()
        return IntegrationResponse.model_validate(integration)

    if provider_upper == "SHOPIFY" and cfg.get("subdomain") and cfg.get("access_token"):
        from app.services.mcp.native.direct_providers import (
            _clean_shopify_subdomain,
            validate_shopify_credentials,
        )

        sub = _clean_shopify_subdomain(str(cfg["subdomain"]))
        tok = str(cfg["access_token"]).strip()
        ok, err_detail = await validate_shopify_credentials(sub, tok)
        if not ok:
            raise HTTPException(status_code=400, detail=err_detail or "Invalid Shopify store credentials.")

        integration.status = "connected"
        integration.credentials_enc = encrypt(json.dumps({"subdomain": sub, "access_token": tok}))
        integration.sync_health = 100
        integration.last_synced = datetime.now(timezone.utc)
        await log_action(db, org_id=org.id, user_id=user.id, action="integration_connected", metadata={"integration_id": str(integration_id), "mode": "admin_token"})
        await db.commit()
        return IntegrationResponse.model_validate(integration)

    from app.services.mcp.composio_gateway import COMPOSIO_TOOLS
    if provider_upper in COMPOSIO_TOOLS:
        from app.config import get_settings

        settings = get_settings()
        callback_url = settings.composio_redirect_url
        if not callback_url:
            if settings.frontend_url:
                callback_url = f"{settings.frontend_url.rstrip('/')}/api/v1/integrations/callback"
            else:
                callback_url = str(request.url_for("oauth_callback"))

        kwargs: dict[str, Any] = {
            "org_id": str(org.id),
            "tool_name": integration.provider,
            "user_id": str(user.id),
            "redirect_url": callback_url,
        }
        if cfg:
            kwargs["config"] = cfg

        try:
            redirect_url = await composio_gateway.connect_tool(**kwargs)
        except TypeError:
            redirect_url = await composio_gateway.connect_tool(
                org_id=str(org.id),
                tool_name=integration.provider,
                user_id=str(user.id),
            )

        if redirect_url:
            return {"redirect_url": redirect_url}

        last_err = getattr(composio_gateway, "last_connect_error", None)
        if last_err and str(last_err).startswith("CREDENTIALS_REQUIRED:"):
            raise HTTPException(
                status_code=400,
                detail=str(last_err).split(":", 2)[-1],
            )
        raise HTTPException(
            status_code=400,
            detail=f"Failed to initiate connection for {integration.provider}. Please make sure COMPOSIO_API_KEY is configured in your .env file."
        )

    if provider_upper == "TALLY":
        is_reachable = await check_tool_connectivity("TALLY", org_id=str(org.id))
        if not is_reachable:
            raise HTTPException(
                status_code=400,
                detail="Could not connect to TALLY server. Please ensure the Nipuna Desktop agent is running."
            )

    if provider_upper == "GSTN":
        org_api_key = str(cfg.get("api_key") or "").strip()
        is_reachable = bool(org_api_key) or await check_tool_connectivity("GSTN", org_id=str(org.id))
        if not is_reachable:
            raise HTTPException(
                status_code=400,
                detail="GSTN API key is not configured. Provide your API Setu / GSTN API Key or set GSTN_API_KEY on the server."
            )

    integration.status = "connected"
    integration.credentials_enc = encrypt(json.dumps(cfg))
    integration.sync_health = 100
    integration.last_synced = datetime.now(timezone.utc)




    await log_action(db, org_id=org.id, user_id=user.id,
                     action="integration_connected",
                     metadata={"integration_id": str(integration_id)})
    await db.commit()
    return IntegrationResponse.model_validate(integration)


@router.post("/{integration_id}/disconnect")
async def disconnect_integration(
    integration_id: UUID,
    org: Organization = Depends(get_current_org),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> IntegrationResponse:
    result = await db.execute(
        select(Integration).where(
            Integration.id == integration_id,
            Integration.org_id == org.id,
        )
    )
    integration = result.scalar_one_or_none()
    if not integration:
        raise HTTPException(status_code=404, detail="Integration not found")

    if integration.status != "connected":
        raise HTTPException(status_code=400, detail="Integration is not connected")

    if integration.composio_connection_id:
        from app.services.mcp.composio_gateway import COMPOSIO_TOOLS
        if integration.provider.upper() in COMPOSIO_TOOLS:
            disconnected = await composio_gateway.disconnect_connection(integration.composio_connection_id)
            if not disconnected:
                import logging
                logging.getLogger(__name__).warning(
                    "Composio remote disconnect returned false for %s (%s); clearing local state anyway.",
                    integration.provider,
                    integration.composio_connection_id,
                )

    integration.status = "disconnected"
    integration.credentials_enc = None
    integration.sync_health = 0
    integration.composio_connection_id = None
    integration.last_synced = None

    disconnect_alert = Alert(
        org_id=org.id,
        rule_id="INTEGRATION_DISCONNECTED",
        severity="warning",
        message=f"Integration '{integration.display_name}' was disconnected.",
    )
    db.add(disconnect_alert)

    await log_action(db, org_id=org.id, user_id=user.id,
                     action="integration_disconnected",
                     metadata={"integration_id": str(integration_id)})
    await db.commit()
    return IntegrationResponse.model_validate(integration)
