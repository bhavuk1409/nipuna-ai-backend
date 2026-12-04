from fastapi import APIRouter, Depends, HTTPException
from jose import JWTError, jwt
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import Optional
import logging

logger = logging.getLogger(__name__)

from app.core.jwks import get_jwks
from app.database import get_db
from app.dependencies import oauth2_scheme
from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.settings import OrgPreferences, WorkspaceSettings
from app.models.user import User
from app.schemas.auth import OnboardingRequest, OnboardingResponse
from app.config import get_settings

router = APIRouter(prefix="/onboarding", tags=["onboarding"])


class SkipOnboardingResponse(BaseModel):
    status: str
    org_id: str




@router.post("", response_model=OnboardingResponse)
async def create_onboarding(
    body: OnboardingRequest,
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> OnboardingResponse:
    """
    Complete workspace setup. This endpoint does NOT use get_current_user
    or get_current_org as dependencies — it decodes the JWT directly so
    that it works even when no user/org row exists yet.
    """
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    # Decode JWT directly
    try:
        jwks = await get_jwks()
        claims = jwt.decode(
            token, jwks, algorithms=["RS256"], options={"verify_aud": False}
        )
    except JWTError as exc:
        logger.warning("JWT decode failed in onboarding: %s", exc)
        raise HTTPException(status_code=401, detail=f"Invalid token: {exc}")

    clerk_user_id: str | None = claims.get("sub")
    clerk_org_id: str | None = claims.get("org_id")

    if not clerk_user_id:
        raise HTTPException(status_code=401, detail="Invalid token claims")

    # Enforce limit of 3 workspaces
    settings = get_settings()
    if settings.clerk_secret_key:
        import httpx
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.get(
                f"https://api.clerk.com/v1/users/{clerk_user_id}/organization_memberships",
                headers={"Authorization": f"Bearer {settings.clerk_secret_key}"},
            )
            if resp.status_code == 200:
                memberships = resp.json().get("data", [])
                if len(memberships) >= 3:
                    raise HTTPException(
                        status_code=400,
                        detail="You have reached the maximum limit of 3 workspaces.",
                    )

    # ── 1. Upsert the user row ──────────────────────────────────────────────
    user_result = await db.execute(
        select(User).where(User.clerk_user_id == clerk_user_id)
    )
    user = user_result.scalar_one_or_none()

    if user is None:
        effective_email = body.email or claims.get("email") or ""
        if effective_email:
            # Multi-org model: pending invites are rows in
            # `organization_members` with `user_id IS NULL` and
            # `status = "pending"`. We don't create a placeholder
            # `User` row in onboarding anymore — the membership
            # table is the source of truth. Find the first pending
            # invite for this email and bind to it.
            pending_result = await db.execute(
                select(OrganizationMember).where(
                    OrganizationMember.email == effective_email.lower(),
                    OrganizationMember.status == "pending",
                    OrganizationMember.user_id.is_(None),
                ).order_by(OrganizationMember.created_at.asc())
            )
            pending_membership = pending_result.scalar_one_or_none()
            if pending_membership is not None:
                # Bind the new user to the existing pending membership.
                user = User(
                    clerk_user_id=clerk_user_id,
                    email=effective_email,
                    first_name=body.first_name or claims.get("first_name") or "",
                    last_name=body.last_name or claims.get("last_name") or "",
                )
                db.add(user)
                await db.flush()  # populate user.id before binding membership
                pending_membership.user_id = user.id
                pending_membership.status = "active"
                user.active_org_id = pending_membership.org_id
                logger.info(
                    "Linked onboarding user %s to pending membership in org %s",
                    effective_email, pending_membership.org_id,
                )
        if user is None:
            user = User(
                clerk_user_id=clerk_user_id,
                email=effective_email,
                first_name=body.first_name or claims.get("first_name") or "",
                last_name=body.last_name or claims.get("last_name") or "",
            )
            db.add(user)
            await db.flush()  # gets user.id without committing

    # ── 2. Find or create the org ───────────────────────────────────────────
    org: Organization | None = None

    # Try by Clerk org_id from JWT first
    if clerk_org_id:
        org_result = await db.execute(
            select(Organization).where(Organization.clerk_org_id == clerk_org_id)
        )
        org = org_result.scalar_one_or_none()

    # Try by user's existing `active_org_id` (the new pointer column).
    # We don't read the legacy `User.org_id` anymore — it was dropped
    # in step 8.
    if org is None and user.active_org_id is not None:
        org_result = await db.execute(
            select(Organization).where(Organization.id == user.active_org_id)
        )
        org = org_result.scalar_one_or_none()

    created_org = org is None
    if org is None:
        # Create a brand new org
        effective_clerk_org_id = clerk_org_id

        if not effective_clerk_org_id:
            # If no clerk_org_id in JWT, try to create it in Clerk using Backend API
            settings = get_settings()
            if settings.clerk_secret_key:
                try:
                    import httpx
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        # 1. Create org in Clerk
                        resp = await client.post(
                            "https://api.clerk.com/v1/organizations",
                            json={
                                "name": body.company_name,
                                "created_by": clerk_user_id,
                            },
                            headers={
                                "Authorization": f"Bearer {settings.clerk_secret_key}",
                                "Content-Type": "application/json",
                            },
                        )
                        if resp.status_code in (200, 201):
                            clerk_org_data = resp.json()
                            new_org_id = clerk_org_data.get("id")
                            if new_org_id:
                                effective_clerk_org_id = new_org_id
                                logger.info("Created Clerk organization '%s' via Backend API: %s (creator: %s)", body.company_name, new_org_id, clerk_user_id)
                        else:
                            logger.warning(
                                "Clerk organization creation failed with status %s: %s",
                                resp.status_code, resp.text[:300]
                            )
                except Exception as exc:
                    logger.warning("Failed to create Clerk organization during onboarding auto-creation: %s", exc)

        # Fallback to local manual ID if Clerk API call failed or is disabled
        if not effective_clerk_org_id:
            effective_clerk_org_id = f"manual_{clerk_user_id}"

        org = Organization(
            clerk_org_id=effective_clerk_org_id,
            name=body.company_name,
            plan="free",
            seats_max=5,
            ai_credits=100,
            industry=body.industry or None,
            team_size=body.team_size or None,
        )
        db.add(org)
        await db.flush()  # gets org.id without committing

    # If the user previously skipped onboarding (`manual_...`), upgrade to a real Clerk org if available
    if org.clerk_org_id.startswith("manual_") and settings.clerk_secret_key:
        try:
            import httpx
            async with httpx.AsyncClient(timeout=10.0) as client:
                resp = await client.post(
                    "https://api.clerk.com/v1/organizations",
                    json={"name": body.company_name, "created_by": clerk_user_id},
                    headers={
                        "Authorization": f"Bearer {settings.clerk_secret_key}",
                        "Content-Type": "application/json",
                    },
                )
                if resp.status_code in (200, 201):
                    new_org_id = resp.json().get("id")
                    if new_org_id:
                        org.clerk_org_id = new_org_id
                        logger.info("Upgraded placeholder org %s to Clerk org %s", org.id, new_org_id)
        except Exception as exc:
            logger.warning("Failed to upgrade placeholder org in Clerk: %s", exc)

    # ── 3. Link user → org via OrganizationMember ───────────────────────
    existing_membership = (await db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.org_id == org.id,
        )
    )).scalar_one_or_none()

    # Only update org metadata if this request created the org or the user is an admin.
    is_org_admin = created_org or (
        existing_membership is not None and existing_membership.role == "admin"
    )
    if is_org_admin:
        org.name = body.company_name
        if body.industry:
            org.industry = body.industry
        if body.team_size:
            org.team_size = body.team_size

    if existing_membership is None:
        jwt_org_role = str(claims.get("org_role") or "")
        assigned_role = "admin" if (created_org or "admin" in jwt_org_role.lower()) else "member"
        new_membership = OrganizationMember(
            user_id=user.id,
            org_id=org.id,
            email=user.email.lower(),
            role=assigned_role,
            status="active",
        )
        db.add(new_membership)

    # Set the user's `active_org_id` (the new pointer column).
    # The legacy `User.org_id` / `User.role` / `User.status` columns
    # were dropped in step 8 — the membership row is the source of
    # truth.
    user.active_org_id = org.id

    # ── 4. Ensure WorkspaceSettings row ────────────────────────────────────
    ws_result = await db.execute(
        select(WorkspaceSettings).where(WorkspaceSettings.org_id == org.id)
    )
    ws = ws_result.scalar_one_or_none()
    if ws is None:
        db.add(WorkspaceSettings(org_id=org.id, name=org.name))
    else:
        ws.name = org.name

    # ── 5. Ensure OrgPreferences row ───────────────────────────────────────
    prefs_result = await db.execute(
        select(OrgPreferences).where(OrgPreferences.org_id == org.id)
    )
    if prefs_result.scalar_one_or_none() is None:
        db.add(
            OrgPreferences(
                org_id=org.id,
                approval_required=False,
                digest_time="09:00",
                escalation_window=24,
            )
        )

    # Update user fields if provided in request body and not already set
    if body.email and user.email != body.email:
        user.email = body.email
    if body.first_name and user.first_name != body.first_name:
        user.first_name = body.first_name
    if body.last_name and user.last_name != body.last_name:
        user.last_name = body.last_name

    # ── 6. Single commit ────────────────────────────────────────────────────
    await db.commit()

    # ── 7. Send Welcome Email ───────────────────────────────────────────────
    email_to_use = body.email or user.email
    if email_to_use:
        import asyncio
        from app.services.notifications.email import dispatch_welcome_email

        first_name_to_use = body.first_name or user.first_name or "there"
        company_name_to_use = body.company_name or org.name or "your company"

        asyncio.create_task(
            dispatch_welcome_email(
                email_to_use,
                first_name=first_name_to_use,
                company_name=company_name_to_use,
            )
        )

    return OnboardingResponse(status="ok", org_id=str(org.id))


@router.post("/skip", response_model=SkipOnboardingResponse)
async def skip_onboarding(
    token: Optional[str] = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db),
) -> SkipOnboardingResponse:
    """Skip org setup and create a placeholder 'My Workspace' so the user
    can access the dashboard immediately.

    The dashboard detects orgs with a `manual_<clerk_user_id>` clerk_org_id
    and displays a persistent setup banner prompting the user to complete
    their organization details or enter an invite code.

    Idempotent: calling this multiple times returns the same placeholder org.
    """
    if not token:
        raise HTTPException(status_code=401, detail="Not authenticated")

    try:
        jwks = await get_jwks()
        claims = jwt.decode(
            token, jwks, algorithms=["RS256"], options={"verify_aud": False}
        )
    except JWTError as exc:
        logger.warning("JWT decode failed in skip_onboarding: %s", exc)
        raise HTTPException(status_code=401, detail=f"Invalid token: {exc}")

    clerk_user_id: str | None = claims.get("sub")
    if not clerk_user_id:
        raise HTTPException(status_code=401, detail="Invalid token claims")

    # ── Find or JIT-create the user row ────────────────────────────────────
    user_result = await db.execute(
        select(User).where(User.clerk_user_id == clerk_user_id)
    )
    user = user_result.scalar_one_or_none()
    if user is None:
        user = User(
            clerk_user_id=clerk_user_id,
            email=claims.get("email") or "",
            first_name=claims.get("first_name") or claims.get("given_name") or "",
            last_name=claims.get("last_name") or claims.get("family_name") or "",
        )
        db.add(user)
        await db.flush()
        logger.info("skip_onboarding: JIT-created user %s", clerk_user_id)

    # ── Find or create the placeholder org ────────────────────────────────
    placeholder_clerk_org_id = f"manual_{clerk_user_id}"

    org_result = await db.execute(
        select(Organization).where(
            Organization.clerk_org_id == placeholder_clerk_org_id
        )
    )
    org = org_result.scalar_one_or_none()

    created_org = org is None
    if org is None:
        org = Organization(
            clerk_org_id=placeholder_clerk_org_id,
            name="My Workspace",
            plan="free",
            seats_max=5,
            ai_credits=100,
        )
        db.add(org)
        await db.flush()

        db.add(WorkspaceSettings(org_id=org.id, name=org.name))
        db.add(
            OrgPreferences(
                org_id=org.id,
                approval_required=False,
                digest_time="09:00",
                escalation_window=24,
            )
        )
        await db.flush()
        logger.info(
            "skip_onboarding: created placeholder org %s for user %s",
            placeholder_clerk_org_id, user.email,
        )

    # ── Ensure admin membership ────────────────────────────────────────────
    mem_result = await db.execute(
        select(OrganizationMember).where(
            OrganizationMember.user_id == user.id,
            OrganizationMember.org_id == org.id,
        )
    )
    if mem_result.scalar_one_or_none() is None:
        db.add(
            OrganizationMember(
                user_id=user.id,
                org_id=org.id,
                email=user.email.lower(),
                role="admin",
                status="active",
            )
        )

    user.active_org_id = org.id
    db.add(user)
    await db.commit()

    logger.info(
        "skip_onboarding: set active_org_id=%s (placeholder) for user %s",
        org.id, user.email,
    )
    return SkipOnboardingResponse(status="ok", org_id=str(org.id))

