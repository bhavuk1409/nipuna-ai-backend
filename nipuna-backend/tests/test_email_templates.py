"""Tests for Google-level transactional email templates and delivery helpers."""

import asyncio
import uuid
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select

from app.database import AsyncSessionLocal
from app.dependencies import get_current_user
from app.main import app
from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.user import User
from app.services.notifications.email import _html_to_plain_text, send_email
from app.services.notifications.templates import (
    render_alert_email,
    render_role_change_email,
    render_verification_code_email,
    render_welcome_email,
)


def test_render_verification_code_email_escapes_and_formats():
    html = render_verification_code_email(
        code="482910",
        recipient_email='alice+<test>@acme.com',
    )
    assert "482910" in html
    assert "alice+&lt;test&gt;@acme.com" in html
    assert "<script>" not in html
    assert "Expires in 10 minutes" in html
    assert "#dadce0" in html


def test_render_welcome_email_includes_company_and_features():
    html = render_welcome_email(
        first_name="Aarav & <Co>",
        company_name='Acme & "Sons"',
        dashboard_url="https://nipunaai.in/dashboard",
    )
    assert "Aarav &amp; &lt;Co&gt;" in html
    assert "Acme &amp; &quot;Sons&quot;" in html
    assert "Zero Hallucination Financial Copilot" in html
    assert "https://nipunaai.in/dashboard" in html
    assert "Launch Command Center" in html


def test_render_role_change_and_alert_emails():
    role_html = render_role_change_email(
        org_name="Acme <Corp>",
        role_display="Admin",
        role_description="Full workspace access",
        updater_name="Priya",
        dashboard_url="https://nipunaai.in/dashboard",
        logo_html='<tr><td><img src="cid:logo_cid" /></td></tr>',
    )
    assert "Acme &lt;Corp&gt;" in role_html
    assert "Admin" in role_html
    assert "cid:logo_cid" in role_html

    warn_html = render_alert_email(
        title="Low AI Credits — Nipuna AI",
        preheader="Credits low",
        severity="warning",
        heading="AI credits are running low",
        message="Top up <soon>.",
        detail_label="Remaining Credits",
        detail_value="5",
        cta_label="Manage Billing",
        cta_url="https://nipunaai.in/settings/billing",
    )
    assert "Billing Notice" in warn_html
    assert "Top up &lt;soon&gt;." in warn_html
    assert "Manage Billing" in warn_html

    crit_html = render_alert_email(
        title="Subscription Expiring — Nipuna AI",
        preheader="Expiring",
        severity="critical",
        heading="Subscription expiring",
        message="Renew now.",
        detail_label="Expiry Date",
        detail_value="2026-12-31",
        cta_label="Renew Subscription",
        cta_url="https://nipunaai.in/settings/billing",
    )
    assert "Action Required" in crit_html
    assert "2026-12-31" in crit_html


def test_html_to_plain_text_strips_markup_cleanly():
    html = render_verification_code_email(code="913402", recipient_email="ops@acme.in")
    text = _html_to_plain_text(html)
    assert "913402" in text
    assert "Verify your identity" in text
    assert "<table" not in text
    assert "color:#" not in text


@pytest.mark.asyncio
async def test_send_email_adds_text_and_sender_display_name():
    captured: list[dict] = []

    class FakeResp:
        status_code = 200
        text = "ok"

        def raise_for_status(self):
            return None

    class FakeAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, headers=None, json=None):
            captured.append(json)
            return FakeResp()

    with (
        patch("app.config.get_settings", return_value=SimpleNamespace(resend_api_key="re_test_123")),
        patch("httpx.AsyncClient", FakeAsyncClient),
    ):
        await send_email(
            to="founder@acme.com",
            subject="Hello",
            html="<p>Welcome to <strong>Nipuna AI</strong></p>",
        )

    assert len(captured) == 1
    assert captured[0]["from"] == "Nipuna AI <alerts@nipunaai.in>"
    assert captured[0]["text"] == "Welcome to Nipuna AI"
    assert captured[0]["to"] == "founder@acme.com"


@pytest.mark.asyncio
async def test_request_email_code_uses_google_verification_template():
    user_id = uuid.uuid4()
    fake_user = MagicMock(spec=User)
    fake_user.id = user_id
    fake_user.email = "verify-test@acme.com"

    mock_send = AsyncMock()
    app.dependency_overrides[get_current_user] = lambda: fake_user
    try:
        with patch("app.services.notifications.email.send_email", mock_send):
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                resp = await client.post("/api/v1/settings/request-email-code")
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 200
    assert mock_send.await_count == 1
    kwargs = mock_send.await_args.kwargs
    assert kwargs["to"] == "verify-test@acme.com"
    assert kwargs["from_email"] == "Nipuna AI <security@nipunaai.in>"
    assert "Account Security" in kwargs["html"]
    assert "verify-test@acme.com" in kwargs["html"]


@pytest.mark.asyncio
async def test_register_workspace_sends_welcome_email_when_requested():
    unique = uuid.uuid4().hex[:8]
    clerk_org_id = f"org_emailtest_{unique}"
    async with AsyncSessionLocal() as session:
        user = User(
            id=uuid.uuid4(),
            clerk_user_id=f"user_emailtest_{unique}",
            email=f"welcome_{unique}@acme.com",
            first_name="Neha",
            last_name="Rao",
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)

    mock_send = AsyncMock()
    app.dependency_overrides[get_current_user] = lambda: user
    try:
        with patch("app.services.notifications.email.send_email", mock_send):
            async with AsyncClient(
                transport=ASGITransport(app=app),
                base_url="http://test",
            ) as client:
                resp = await client.post(
                    "/api/v1/auth/register-workspace",
                    json={
                        "clerk_org_id": clerk_org_id,
                        "name": "Acme Robotics",
                        "industry": "AI",
                        "team_size": "1-10",
                        "email": f"welcome_{unique}@acme.com",
                        "first_name": "Neha",
                        "last_name": "Rao",
                        "send_welcome": True,
                    },
                )
            await asyncio.sleep(0.05)
    finally:
        app.dependency_overrides.clear()

    assert resp.status_code == 201
    assert mock_send.await_count == 1
    kwargs = mock_send.await_args.kwargs
    assert kwargs["to"] == f"welcome_{unique}@acme.com"
    assert kwargs["from_email"] == "Nipuna AI <onboarding@nipunaai.in>"
    assert "Neha" in kwargs["subject"]
    assert "Acme Robotics" in kwargs["html"]
    assert "Zero Hallucination Financial Copilot" in kwargs["html"]

    # Clean up inserted test rows
    async with AsyncSessionLocal() as session:
        org = (
            await session.execute(select(Organization).where(Organization.clerk_org_id == clerk_org_id))
        ).scalar_one_or_none()
        if org:
            members = (
                await session.execute(select(OrganizationMember).where(OrganizationMember.org_id == org.id))
            ).scalars().all()
            for m in members:
                await session.delete(m)
            await session.delete(org)
        db_user = (
            await session.execute(select(User).where(User.id == user.id))
        ).scalar_one_or_none()
        if db_user:
            await session.delete(db_user)
        await session.commit()
