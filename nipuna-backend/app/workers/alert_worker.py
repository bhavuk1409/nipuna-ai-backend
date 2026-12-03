import logging

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker

from app.config import get_settings
from app.models.alert import Alert
from app.models.organization import Organization
from app.models.organization_member import OrganizationMember
from app.models.user import User
from app.workers.celery_app import celery_app

logger = logging.getLogger(__name__)

settings = get_settings()
sync_engine = create_engine(settings.sync_database_url)
SyncSessionLocal = sessionmaker(bind=sync_engine)


def _find_org_admin(session: Session, org_id) -> User | None:
    """Find an active admin in this org via the membership table.

    Multi-org model: `User.role` is the legacy single-org column. The
    `OrganizationMember.role` row is the source of truth. We pick the
    oldest active admin in the org (tie-break: lowest `id`) so the
    alert email goes to a stable recipient.

    Falls back to the legacy `User.org_id` / `User.role` query if no
    membership row exists yet (this can happen for users created
    during the migration window before the dep seeded the row).
    """
    admin_user_id = session.execute(
        select(OrganizationMember.user_id).where(
            OrganizationMember.org_id == org_id,
            OrganizationMember.role == "admin",
            OrganizationMember.status == "active",
        ).order_by(OrganizationMember.created_at.asc(), OrganizationMember.id.asc()).limit(1)
    ).scalar_one_or_none()
    if admin_user_id is not None:
        return session.get(User, admin_user_id)
    # Legacy fallback during the migration window.
    return session.execute(
        select(User).where(User.org_id == org_id, User.role == "admin")
    ).scalar_one_or_none()


def _get_redis():
    import redis as redis_lib
    try:
        return redis_lib.from_url(settings.redis_url)
    except Exception:
        return None


@celery_app.task(name="app.workers.alert_worker.run_all_alert_checks")
def run_all_alert_checks() -> dict[str, int]:
    session = SyncSessionLocal()
    r = _get_redis()
    orgs_checked = 0
    alerts_created = 0

    try:
        orgs = session.execute(select(Organization)).scalars().all()

        for org in orgs:
            orgs_checked += 1
            try:
                alerts_created += _check_credit_low(session, org, r)
                alerts_created += _check_agent_idle(session, org, r)
                alerts_created += _check_integration_error(session, org, r)
                alerts_created += _check_subscription_expiry(session, org, r)
            except Exception as exc:
                logger.exception("Error checking org %s: %s", org.id, exc)
                continue
    finally:
        session.close()
        if r:
            r.close()

    return {"organizations_checked": orgs_checked, "alerts_created": alerts_created}


def _should_fire(org_id: str, rule_id: str, r) -> bool:
    if r is None:
        return True
    try:
        key = f"alert_dedup:{org_id}:{rule_id}"
        if r.exists(key):
            return False
        r.setex(key, 86400, "1")
        return True
    except Exception:
        return True


def _check_credit_low(session: Session, org: Organization, r) -> int:
    if org.ai_credits >= 10:
        return 0
    if not _should_fire(str(org.id), "CREDIT_LOW", r):
        return 0

    alert = Alert(org_id=org.id, rule_id="CREDIT_LOW", severity="warning",
                  message=f"AI credits low: {org.ai_credits} remaining")
    session.add(alert)
    session.commit()

    admin = _find_org_admin(session, org.id)
    if admin:
        from app.services.notifications.templates import render_alert_email

        email_html = render_alert_email(
            title="Low AI Credits — Nipuna AI",
            preheader=f"Your workspace has {org.ai_credits} AI credits remaining. Top up to avoid interruptions.",
            severity="warning",
            heading="AI credits are running low",
            message=(
                f"Your workspace {org.name} is running low on AI credits. "
                "Top up your balance so automated workflows and assistant queries continue without interruption."
            ),
            detail_label="Remaining Credits",
            detail_value=str(org.ai_credits),
            cta_label="Manage Billing",
            cta_url=f"{settings.frontend_url.rstrip('/')}/settings/billing",
        )
        asyncio.create_task(
            send_email(admin.email, "Low AI Credits — Nipuna AI", email_html)
        )
    return 1


def _check_agent_idle(session: Session, org: Organization, r) -> int:
    from datetime import datetime, timedelta, timezone
    from app.models.agent import Agent
    from app.models.conversation import Message

    cutoff = datetime.now(timezone.utc) - timedelta(hours=24)
    idle_agents = session.execute(
        select(Agent).where(
            Agent.org_id == org.id,
            Agent.status == "active",
        )
    ).scalars().all()

    active_ids = [a.id for a in idle_agents]
    if not active_ids:
        return 0

    recent_msg_conv_ids = session.execute(
        select(Message.conversation_id)
        .where(Message.created_at >= cutoff)
    ).scalars().all()

    count = 0
    for agent in idle_agents:
        if not _should_fire(str(org.id), f"AGENT_IDLE:{agent.id}", r):
            continue
        alert = Alert(org_id=org.id, rule_id="AGENT_IDLE", severity="info",
                      message=f"Agent '{agent.name}' has been idle for over 24 hours")
        session.add(alert)
        count += 1

    if count:
        session.commit()
    return count


def _check_integration_error(session: Session, org: Organization, r) -> int:
    from app.models.integration import Integration

    bad_integrations = session.execute(
        select(Integration).where(
            Integration.org_id == org.id,
            Integration.sync_health < 80,
        )
    ).scalars().all()

    count = 0
    for integration in bad_integrations:
        if not _should_fire(str(org.id), "INTEGRATION_ERROR", r):
            continue
        alert = Alert(org_id=org.id, rule_id="INTEGRATION_ERROR", severity="warning",
                      message=f"Integration '{integration.display_name}' has sync health {integration.sync_health}")
        session.add(alert)
        count += 1

    if count:
        session.commit()
    return count




def _check_subscription_expiry(session: Session, org: Organization, r) -> int:
    from app.models.billing import BillingEvent
    from datetime import datetime, timedelta, timezone

    latest = session.execute(
        select(BillingEvent)
        .where(BillingEvent.org_id == org.id, BillingEvent.status == "paid")
        .order_by(BillingEvent.created_at.desc())
        .limit(1)
    ).scalar_one_or_none()

    if not latest:
        return 0

    expires = latest.created_at + timedelta(days=30)
    if expires > datetime.now(timezone.utc) + timedelta(days=7):
        return 0

    if not _should_fire(str(org.id), "SUBSCRIPTION_EXPIRY", r):
        return 0

    alert = Alert(org_id=org.id, rule_id="SUBSCRIPTION_EXPIRY", severity="critical",
                  message=f"Subscription expires on {expires.date()}")
    session.add(alert)
    session.commit()

    admin = session.execute(
        select(User).where(User.org_id == org.id, User.role == "admin")
    ).scalar_one_or_none()
    if admin:
        import asyncio
        from app.services.notifications.email import send_email
        from app.services.notifications.templates import render_alert_email
        from app.services.notifications.whatsapp import send_whatsapp

        email_html = render_alert_email(
            title="Subscription Expiring — Nipuna AI",
            preheader=f"Your Nipuna AI subscription for {org.name} expires on {expires.date()}.",
            severity="critical",
            heading="Workspace subscription expiring soon",
            message=(
                f"Your subscription for {org.name} is scheduled to expire soon. "
                "Renew your plan to keep integrations, workflows, and team access uninterrupted."
            ),
            detail_label="Expiry Date",
            detail_value=str(expires.date()),
            cta_label="Renew Subscription",
            cta_url=f"{settings.frontend_url.rstrip('/')}/settings/billing",
        )
        asyncio.create_task(
            send_email(admin.email, "Subscription Expiring — Nipuna AI", email_html)
        )
        if admin.phone:
            asyncio.create_task(
                send_whatsapp(admin.phone, f"Your Nipuna AI subscription expires on {expires.date()}.")
            )
    return 1
