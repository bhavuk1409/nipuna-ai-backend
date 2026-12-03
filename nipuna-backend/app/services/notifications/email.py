import asyncio
import logging

logger = logging.getLogger(__name__)


def _html_to_plain_text(html: str) -> str:
    """Convert an HTML email body into clean readable plain text."""
    import html as _html
    import re

    text = re.sub(r"<(style|script|title)[^>]*>.*?</\1>", "", html, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</(p|div|tr|h[1-6]|li)>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<a\s+[^>]*href=[\"']([^\"']+)[\"'][^>]*>(.*?)</a>", r"\2 (\1)", text, flags=re.IGNORECASE | re.DOTALL)
    text = re.sub(r"<[^>]+>", "", text)
    text = _html.unescape(text)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()]
    collapsed: list[str] = []
    for line in lines:
        if not line:
            if collapsed and collapsed[-1] != "":
                collapsed.append("")
        else:
            collapsed.append(line)
    return "\n".join(collapsed).strip()


async def send_email(
    to: str,
    subject: str,
    html: str,
    from_email: str = "Nipuna AI <alerts@nipunaai.in>",
    attachments: list[dict] | None = None,
) -> None:
    from app.config import get_settings

    settings = get_settings()
    api_key = settings.resend_api_key

    if not api_key:
        logger.warning("Resend email not configured")
        return

    import httpx

    sender = (
        f"Nipuna AI <{from_email}>"
        if "@" in from_email and "<" not in from_email
        else from_email
    )
    plain_text = _html_to_plain_text(html)

    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            payload = {
                "from": sender,
                "to": to,
                "subject": subject,
                "html": html,
                "text": plain_text,
            }
            if attachments:
                payload["attachments"] = attachments

            async with httpx.AsyncClient(timeout=15.0) as client:
                resp = await client.post(
                    "https://api.resend.com/emails",
                    headers={
                        "Authorization": f"Bearer {api_key}",
                        "Content-Type": "application/json",
                    },
                    json=payload,
                )
                if resp.status_code >= 500:
                    await asyncio.sleep(2 ** attempt)
                    continue
                resp.raise_for_status()
                return
        except Exception as exc:
            last_exc = exc
            logger.warning("Email attempt %d failed: %s", attempt + 1, exc)

    if last_exc:
        logger.error("Email send failed after 3 retries: %s", last_exc)


async def dispatch_welcome_email(
    to_email: str,
    first_name: str | None = None,
    company_name: str | None = None,
) -> None:
    """Render and send the Nipuna AI welcome email via Resend."""
    from app.config import get_settings
    from app.services.notifications.templates import render_welcome_email

    settings = get_settings()
    first = first_name or "there"
    company = company_name or "your company"
    dashboard_url = f"{settings.frontend_url.rstrip('/')}/dashboard"
    await send_email(
        to=to_email,
        subject=f"Welcome to Nipuna AI, {first}!",
        html=render_welcome_email(
            first_name=first,
            company_name=company,
            dashboard_url=dashboard_url,
        ),
        from_email="Nipuna AI <onboarding@nipunaai.in>",
    )
