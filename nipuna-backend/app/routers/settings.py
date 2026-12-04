import hmac
import hashlib
import logging
import time
import random

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database import get_db
from app.dependencies import get_current_org, get_current_user
from app.models.organization import Organization
from app.models.settings import OrgPreferences, WorkspaceSettings
from app.models.user import User
from app.schemas.settings import (
    PreferencesResponse,
    PreferencesUpdate,
    WorkspaceResponse,
    WorkspaceUpdate,
)
from app.utils.audit import log_action

import httpx

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/settings", tags=["settings"])


@router.get("/workspace", response_model=WorkspaceResponse)
async def get_workspace(
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> WorkspaceResponse:
    result = await db.execute(
        select(WorkspaceSettings).where(WorkspaceSettings.org_id == org.id)
    )
    ws = result.scalar_one_or_none()
    return WorkspaceResponse(name=ws.name if ws else org.name)


@router.put("/workspace")
async def update_workspace(
    body: WorkspaceUpdate,
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    result = await db.execute(
        select(WorkspaceSettings).where(WorkspaceSettings.org_id == org.id)
    )
    ws = result.scalar_one_or_none()
    if ws:
        ws.name = body.name
    else:
        ws = WorkspaceSettings(org_id=org.id, name=body.name)
        db.add(ws)
    await db.commit()
    return {"status": "ok"}


class DeleteWorkspaceBody(BaseModel):
    confirm_name: str


@router.delete("/workspace/{clerk_org_id}")
async def delete_workspace(
    clerk_org_id: str,
    body: DeleteWorkspaceBody,
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    """Permanently delete a workspace.

    Only workspace admins (role='admin') may call this. The caller must
    confirm the deletion by passing the exact workspace name in
    ``confirm_name``. Personal/manual workspaces (placeholder orgs
    auto-created during onboarding) are blocked from deletion here.
    """
    # Block any attempt to delete a personal/manual workspace
    if clerk_org_id.startswith("manual_") or clerk_org_id == "manual":
        raise HTTPException(
            status_code=400,
            detail="Personal workspaces cannot be deleted.",
        )

    # Fetch the organization
    result = await db.execute(
        select(Organization).where(Organization.clerk_org_id == clerk_org_id)
    )
    org = result.scalar_one_or_none()
    if not org:
        raise HTTPException(status_code=404, detail="Workspace not found")

    # Verify confirmation name
    if body.confirm_name != org.name:
        raise HTTPException(
            status_code=400,
            detail="Confirmation name does not match workspace name",
        )

    # ── Check admin role in our own DB (fast, no Clerk round-trip needed) ──
    from app.models.organization_member import OrganizationMember
    mem_result = await db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.org_id == org.id,
            OrganizationMember.status == "active",
        )
    )
    membership = mem_result.scalar_one_or_none()
    if membership is None or membership.role not in ("admin",):
        raise HTTPException(
            status_code=403,
            detail="Only workspace admins can delete this workspace.",
        )

    # ── Safety: clear active_org_id for all users in this org ──────────────
    # The FK ON DELETE CASCADE on organization_members.org_id cleans up
    # membership rows automatically. We just need to null out active_org_id
    # for any user who had this org as their active workspace.
    users_result = await db.execute(
        select(User).where(User.active_org_id == org.id)
    )
    active_users = users_result.scalars().all()
    for u in active_users:
        u.active_org_id = None
        db.add(u)

    # Log before deleting
    await log_action(
        db,
        org_id=org.id,
        user_id=user.id,
        action="workspace_deleted",
        metadata={"org_id": str(org.id), "name": org.name},
    )

    # ── Delete from Clerk (best-effort) ────────────────────────────────────
    settings = get_settings()
    if settings.clerk_secret_key and clerk_org_id.startswith("org_"):
        try:
            async with httpx.AsyncClient() as client:
                clerk_resp = await client.delete(
                    f"https://api.clerk.com/v1/organizations/{clerk_org_id}",
                    headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
                )
                if clerk_resp.status_code not in (200, 204, 404):
                    logger.warning(
                        "Clerk delete org returned %s: %s",
                        clerk_resp.status_code, clerk_resp.text,
                    )
        except Exception as exc:
            logger.warning("Failed to delete org from Clerk (will still delete from DB): %s", exc)

    await db.delete(org)
    await db.commit()

    logger.info("Workspace %s (%s) deleted by user %s", org.name, org.id, user.id)
    return {"status": "workspace deleted"}




@router.get("/preferences", response_model=PreferencesResponse)
async def get_preferences(
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> PreferencesResponse:
    result = await db.execute(
        select(OrgPreferences).where(OrgPreferences.org_id == org.id)
    )
    prefs = result.scalar_one_or_none()
    if prefs:
        return PreferencesResponse(
            approval_required=prefs.approval_required,
            digest_time=prefs.digest_time,
            escalation_window=prefs.escalation_window,
        )
    return PreferencesResponse(
        approval_required=False,
        digest_time="09:00",
        escalation_window=24,
    )


@router.put("/preferences")
async def update_preferences(
    body: PreferencesUpdate,
    org: Organization = Depends(get_current_org),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    result = await db.execute(
        select(OrgPreferences).where(OrgPreferences.org_id == org.id)
    )
    prefs = result.scalar_one_or_none()
    if prefs:
        prefs.approval_required = body.approval_required
        prefs.digest_time = body.digest_time
        prefs.escalation_window = body.escalation_window
    else:
        prefs = OrgPreferences(
            org_id=org.id,
            approval_required=body.approval_required,
            digest_time=body.digest_time,
            escalation_window=body.escalation_window,
        )
        db.add(prefs)
    await db.commit()
    return {"status": "ok"}


@router.delete("/account")
async def delete_account(
    body: dict[str, str],
    org: Organization = Depends(get_current_org),
    user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
) -> dict[str, str]:
    confirm = body.get("confirm", "")
    if confirm != "DELETE MY ACCOUNT":
        raise HTTPException(status_code=400, detail="Confirmation string must match exactly")

    settings = get_settings()
    if settings.clerk_secret_key:
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.delete(
                    f"https://api.clerk.com/v1/users/{user.clerk_user_id}",
                    headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
                )
                if resp.status_code not in (200, 204, 404):
                    logger.warning("Clerk API returned non-success code %s during user deletion", resp.status_code)
        except Exception as exc:
            logger.exception("Unexpected error during Clerk user deletion: %s", exc)

    await log_action(db, org_id=org.id, user_id=user.id,
                     action="account_deleted",
                     metadata={"org_id": str(org.id)})
    # Multi-org semantics: deleting the user deletes only the user
    # row. The FK `organization_members.user_id` ON DELETE CASCADE
    # cleans up the user's memberships; the org persists if other
    # members remain. If this user was the org's sole admin, the
    # org becomes admin-less — the next org owner must promote
    # another member manually. (We log a warning so it's visible.)
    from sqlalchemy import func as sql_func
    from app.models.organization_member import OrganizationMember
    other_admin_count = (await db.execute(
        select(sql_func.count())
        .select_from(OrganizationMember)
        .where(
            OrganizationMember.org_id == org.id,
            OrganizationMember.role == "admin",
            OrganizationMember.status == "active",
            OrganizationMember.user_id != user.id,
        )
    )).scalar_one()
    if other_admin_count == 0:
        logger.warning(
            "User %s was the only admin in org %s; org now has zero admins.",
            user.id, org.id,
        )

    user_id_to_delete = user.id
    await db.delete(user)
    await db.commit()
    # Cascade may have nulled the FK to this user; no further work.

    return {"status": "account deleted"}





@router.post("/request-email-code")
async def request_email_code(
    user: User = Depends(get_current_user),
) -> dict[str, str]:
    import secrets
    from app.services.notifications.email import send_email

    # Cryptographically random 6-digit verification code (never log plaintext OTP)
    code = "".join(secrets.choice("0123456789") for _ in range(6))

    # Send code via email
    from app.services.notifications.templates import render_verification_code_email

    try:
        await send_email(
            to=user.email,
            subject="Verify your identity — Nipuna AI",
            html=render_verification_code_email(
                code=code,
                recipient_email=user.email,
            ),
            from_email="Nipuna AI <security@nipunaai.in>",
        )
    except Exception as e:
        logger.error("Failed to send verification email: %s", e)

    # Generate a secure signature of the code with a single-use nonce
    settings = get_settings()
    hmac_secret = settings.clerk_secret_key or settings.encryption_key
    if not hmac_secret:
        raise HTTPException(status_code=500, detail="Verification service is not configured")

    expiry = int(time.time()) + 600  # 10 minutes
    nonce = secrets.token_hex(8)
    message = f"{user.id}:{code}:{expiry}:{nonce}"
    sig = hmac.new(
        hmac_secret.encode(),
        message.encode(),
        hashlib.sha256,
    ).hexdigest()

    return {"signature": f"{expiry}:{nonce}:{sig}"}


# Track used OTP nonces and failed attempts in-memory (with TTL cleanup)
_OTP_USED_NONCES: dict[str, int] = {}
_OTP_FAILED_ATTEMPTS: dict[str, int] = {}
_OTP_MAX_ATTEMPTS = 5


@router.post("/verify-email-code")
async def verify_email_code(
    body: dict[str, str],
    user: User = Depends(get_current_user),
) -> dict[str, bool]:
    entered_code = body.get("code", "")
    signature = body.get("signature", "")

    if not entered_code or not signature:
        raise HTTPException(status_code=400, detail="Code and signature are required")

    parts = signature.split(":")
    if len(parts) == 3:
        expiry_str, nonce, sig = parts
    elif len(parts) == 2:
        expiry_str, sig = parts
        nonce = ""
    else:
        raise HTTPException(status_code=400, detail="Invalid signature format")

    try:
        expiry = int(expiry_str)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid signature format")

    now = int(time.time())
    if now > expiry:
        raise HTTPException(status_code=400, detail="Verification code has expired")

    # Purge expired entries
    for k in [k for k, exp in _OTP_USED_NONCES.items() if exp < now]:
        _OTP_USED_NONCES.pop(k, None)
        _OTP_FAILED_ATTEMPTS.pop(k, None)

    nonce_key = f"{user.id}:{nonce or sig}"
    if nonce_key in _OTP_USED_NONCES:
        raise HTTPException(status_code=400, detail="Verification code has already been used")
    if _OTP_FAILED_ATTEMPTS.get(nonce_key, 0) >= _OTP_MAX_ATTEMPTS:
        raise HTTPException(status_code=429, detail="Too many failed verification attempts. Request a new code.")

    settings = get_settings()
    hmac_secret = settings.clerk_secret_key or settings.encryption_key
    if not hmac_secret:
        raise HTTPException(status_code=500, detail="Verification service is not configured")

    message = f"{user.id}:{entered_code}:{expiry_str}:{nonce}" if nonce else f"{user.id}:{entered_code}:{expiry_str}"
    expected_sig = hmac.new(
        hmac_secret.encode(),
        message.encode(),
        hashlib.sha256,
    ).hexdigest()

    if not hmac.compare_digest(expected_sig, sig):
        _OTP_FAILED_ATTEMPTS[nonce_key] = _OTP_FAILED_ATTEMPTS.get(nonce_key, 0) + 1
        raise HTTPException(status_code=400, detail="Incorrect verification code")

    _OTP_USED_NONCES[nonce_key] = expiry
    _OTP_FAILED_ATTEMPTS.pop(nonce_key, None)
    return {"verified": True}


@router.post("/verify-password")
async def verify_password(
    body: dict[str, str],
    user: User = Depends(get_current_user),
) -> dict[str, bool]:
    password = body.get("password", "")
    if not password:
        raise HTTPException(status_code=400, detail="Password is required")

    settings = get_settings()
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"https://api.clerk.com/v1/users/{user.clerk_user_id}/verify_password",
            headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
            json={"password": password},
        )
        if resp.status_code != 200:
            error_msg = "Incorrect password"
            try:
                error_data = resp.json()
                if "errors" in error_data and len(error_data["errors"]) > 0:
                    error_msg = error_data["errors"][0]["message"]
            except Exception:
                pass
            raise HTTPException(status_code=400, detail=error_msg)

        data = resp.json()
        return {"verified": data.get("verified", False)}

