import logging
import uuid
from app.services.notifications.email import send_email

logger = logging.getLogger(__name__)


async def send_role_change_email(
    to_email: str,
    org_name: str,
    role: str,
    updater_name: str,
    logo_url: str | None = None,
    from_email: str = "alerts@nipunaai.in",
) -> None:
    role_display = role.title()
    subject = f"Your role in {org_name} has been updated — Nipuna AI"

    role_description = {
        "admin": "You now have full access to manage members, integrations, and settings.",
        "member": "You can now build workflows, run agents, and collaborate with your team.",
        "viewer": "You now have read-only access to dashboards and reports.",
        "owner": "You now have full ownership and control of the workspace.",
    }.get(role.lower(), f"You now have {role_display} access.")

    org_initials = "".join(w[0].upper() for w in org_name.split()[:2]) if org_name else "NA"

    # Render logo or initials fallback (allow both HTTP URLs and inline CID attachments for Base64)
    attachments = None
    email_logo_src = None

    if logo_url:
        if logo_url.startswith("data:image/"):
            try:
                header, base64_data = logo_url.split(",", 1)
                ext = "png"
                if "jpeg" in header or "jpg" in header:
                    ext = "jpg"
                elif "gif" in header:
                    ext = "gif"
                elif "webp" in header:
                    ext = "webp"
                
                attachments = [
                    {
                        "content": base64_data,
                        "filename": f"logo.{ext}",
                        "id": "logo_cid"
                    }
                ]
                email_logo_src = "cid:logo_cid"
            except Exception as e:
                logger.error("Failed to parse Base64 logo: %s", e)
        elif logo_url.startswith("http"):
            email_logo_src = logo_url

    if email_logo_src:
        org_logo_html = f"""
              <tr>
                <td style="padding-bottom:16px;">
                  <img src="{email_logo_src}" width="48" height="48" style="border-radius:10px;display:block;border:1px solid #dadce0;object-fit:cover;" alt="{org_initials}" />
                </td>
              </tr>
        """
    else:
        org_logo_html = ""

    from app.config import get_settings
    from app.services.notifications.templates import render_role_change_email

    settings = get_settings()
    dashboard_url = f"{settings.frontend_url.rstrip('/')}/dashboard"
    html = render_role_change_email(
        org_name=org_name,
        role_display=role_display,
        role_description=role_description,
        updater_name=updater_name,
        dashboard_url=dashboard_url,
        logo_html=org_logo_html,
    )

    try:
        await send_email(
            to=to_email,
            subject=subject,
            html=html,
            from_email=from_email,
            attachments=attachments,
        )
        logger.info(
            "Sent role update email to %s for org %s (role=%s)",
            to_email,
            org_name,
            role,
        )
    except Exception as e:
        logger.error(
            "Failed to send role update email to %s for org %s: %s",
            to_email,
            org_name,
            e,
        )
