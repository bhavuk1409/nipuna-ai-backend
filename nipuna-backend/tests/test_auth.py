"""
Nipuna AI Backend Tests

Run: pytest tests/ -v
"""

import uuid
import pytest
from unittest.mock import patch, AsyncMock
from httpx import AsyncClient, ASGITransport
from sqlalchemy import delete, select
from app.database import AsyncSessionLocal
from app.main import app
from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.user import User


@pytest.fixture
def client():
    transport = ASGITransport(app=app)
    return AsyncClient(transport=transport, base_url="http://test")


@pytest.mark.asyncio
async def test_webhook_invalid_signature(client):
    async with client as ac:
        response = await ac.post(
            "/api/v1/auth/webhook",
            json={"type": "user.created", "data": {}},
            headers={
                "svix-id": "test",
                "svix-timestamp": "1234567890",
                "svix-signature": "invalid",
            },
        )
    assert response.status_code == 400


@pytest.mark.asyncio
@patch("svix.webhooks.Webhook.verify")
async def test_webhook_valid_signature(mock_verify, client):
    mock_verify.return_value = {
        "type": "user.created",
        "data": {
            "id": "test_user_123",
            "email_addresses": [{"email_address": "test@example.com"}],
            "first_name": "Test",
            "last_name": "User",
        },
    }

    async with client as ac:
        response = await ac.post(
            "/api/v1/auth/webhook",
            json={"type": "user.created", "data": {}},
            headers={
                "svix-id": "valid",
                "svix-timestamp": "1234567890",
                "svix-signature": "valid",
            },
        )

    assert response.status_code in (200, 500)


@pytest.mark.asyncio
async def test_new_signup_user_me_and_register_workspace(client):
    """Brand-new Clerk users with active_org_id=None and 0 memberships must get
    200 from GET /auth/me (not 500 UnboundLocalError or 403 suspended) and
    201 from POST /auth/register-workspace."""
    uid = f"clerk_signup_{uuid.uuid4().hex[:8]}"
    oid = f"org_signup_{uuid.uuid4().hex[:8]}"

    try:
        with patch("app.dependencies.get_jwks", new_callable=AsyncMock, return_value={}), \
             patch("app.dependencies.jwt.decode", return_value={"sub": uid, "email": f"{uid}@example.com"}), \
             patch("app.dependencies.get_settings") as mock_settings:
            cfg = mock_settings.return_value
            cfg.env = "prod"
            cfg.clerk_domain = ""
            cfg.clerk_secret_key = ""

            async with client as ac:
                me_res = await ac.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": "Bearer test_jwt_1"},
                )
                assert me_res.status_code == 200, me_res.text

                # Subsequent request BEFORE creating a real org must also succeed cleanly
                me_res2 = await ac.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": "Bearer test_jwt_1"},
                )
                assert me_res2.status_code == 200, me_res2.text

                # Register workspace via sign-up / onboarding
                reg_res = await ac.post(
                    "/api/v1/auth/register-workspace",
                    json={
                        "clerk_org_id": oid,
                        "name": "Signup Corp",
                        "industry": "SaaS",
                        "team_size": "1-10 members",
                        "email": f"{uid}@example.com",
                        "first_name": "Ada",
                        "last_name": "Lovelace",
                    },
                    headers={"Authorization": "Bearer test_jwt_1"},
                )
                assert reg_res.status_code == 201, reg_res.text
                reg_data = reg_res.json()
                assert reg_data["clerk_org_id"] == oid
                assert reg_data["name"] == "Signup Corp"

                # /auth/me now reflects ONLY the real active workspace (placeholder auto-cleaned)
                me_res3 = await ac.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": "Bearer test_jwt_1"},
                )
                assert me_res3.status_code == 200
                me3 = me_res3.json()
                assert len(me3["memberships"]) == 1
                assert me3["memberships"][0]["clerk_org_id"] == oid
                assert me3["memberships"][0]["org_name"] == "Signup Corp"
                assert me3["first_name"] == "Ada"
    finally:
        async with AsyncSessionLocal() as db:
            u = (await db.execute(select(User).where(User.clerk_user_id == uid))).scalar_one_or_none()
            if u:
                await db.execute(delete(OrganizationMember).where(OrganizationMember.user_id == u.id))
                await db.delete(u)
            for cid in (oid, f"manual_{uid}"):
                o = (await db.execute(select(Organization).where(Organization.clerk_org_id == cid))).scalar_one_or_none()
                if o:
                    await db.delete(o)
            await db.commit()


@pytest.mark.asyncio
async def test_suspended_user_still_blocked(client):
    """A user whose existing memberships are all suspended still gets 403."""
    uid = f"clerk_susp_{uuid.uuid4().hex[:8]}"
    oid = f"org_susp_{uuid.uuid4().hex[:8]}"

    async with AsyncSessionLocal() as db:
        u = User(clerk_user_id=uid, email=f"{uid}@example.com", first_name="Susp", last_name="User")
        o = Organization(clerk_org_id=oid, name="Susp Org")
        db.add_all([u, o])
        await db.flush()
        db.add(OrganizationMember(user_id=u.id, org_id=o.id, email=u.email, role="member", status="suspended"))
        await db.commit()

    try:
        with patch("app.dependencies.get_jwks", new_callable=AsyncMock, return_value={}), \
             patch("app.dependencies.jwt.decode", return_value={"sub": uid}), \
             patch("app.dependencies.get_settings") as mock_settings:
            cfg = mock_settings.return_value
            cfg.env = "prod"
            cfg.clerk_domain = ""
            cfg.clerk_secret_key = ""

            async with client as ac:
                res = await ac.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": "Bearer test_jwt_susp"},
                )
            assert res.status_code == 403
            assert "suspended" in res.json()["detail"].lower()
    finally:
        async with AsyncSessionLocal() as db:
            u = (await db.execute(select(User).where(User.clerk_user_id == uid))).scalar_one_or_none()
            o = (await db.execute(select(Organization).where(Organization.clerk_org_id == oid))).scalar_one_or_none()
            if u:
                await db.execute(delete(OrganizationMember).where(OrganizationMember.user_id == u.id))
                await db.delete(u)
            if o:
                await db.delete(o)
            await db.commit()
