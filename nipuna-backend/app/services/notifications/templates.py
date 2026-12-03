"""Unified Google-inspired transactional email design system for Nipuna AI.

Every email uses bulletproof table layout + 100% inline CSS so typography,
cards, OTP badges, and CTAs render consistently across Gmail, Apple Mail,
and Outlook without relying on `<style>` blocks.
"""
from __future__ import annotations

import html
from typing import Literal

_FONT_STACK = (
    "'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, "
    "Helvetica, Arial, sans-serif"
)
_MONO_STACK = (
    "'SF Mono', SFMono-Regular, Menlo, Monaco, Consolas, 'Liberation Mono', "
    "'Courier New', monospace"
)
_LOGO_URL = "https://www.nipunaai.in/logo.png"


def _esc(value: object) -> str:
    return html.escape(str(value or ""), quote=True)


def render_email_shell(
    *,
    title: str,
    preheader: str,
    badge: str,
    badge_tone: Literal["neutral", "blue", "amber", "red", "green"] = "neutral",
    heading: str,
    intro_html: str,
    body_html: str,
    cta_label: str | None = None,
    cta_url: str | None = None,
    footer_note: str | None = None,
    custom_logo_html: str = "",
) -> str:
    """Wrap email content in a consistent Google-level inline-styled card."""
    badge_styles = {
        "neutral": ("#f1f3f4", "#3c4043"),
        "blue": ("#e8f0fe", "#1967d2"),
        "amber": ("#fef7e0", "#b06000"),
        "red": ("#fce8e6", "#c5221f"),
        "green": ("#e6f4ea", "#137333"),
    }
    badge_bg, badge_fg = badge_styles[badge_tone]

    cta_block = ""
    if cta_label and cta_url:
        cta_block = f"""
        <tr>
          <td style="padding:24px 0 4px 0;">
            <table role="presentation" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td style="border-radius:8px;background-color:#111111;">
                  <a href="{_esc(cta_url)}"
                     target="_blank"
                     style="display:inline-block;padding:12px 24px;font-family:{_FONT_STACK};font-size:13.5px;font-weight:600;line-height:20px;color:#ffffff;text-decoration:none;border-radius:8px;">
                    {_esc(cta_label)}
                  </a>
                </td>
              </tr>
            </table>
          </td>
        </tr>
        """

    note_html = (
        _esc(footer_note)
        if footer_note
        else "This is an automated security and operations email from Nipuna AI."
    )

    return f"""<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta http-equiv="X-UA-Compatible" content="IE=edge" />
  <title>{_esc(title)}</title>
</head>
<body style="margin:0;padding:0;background-color:#f8f9fa;font-family:{_FONT_STACK};-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;color:#202124;">
  <!-- Hidden inbox preview text -->
  <div style="display:none;font-size:1px;line-height:1px;max-height:0px;max-width:0px;opacity:0;overflow:hidden;mso-hide:all;">
    {_esc(preheader)}&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;
  </div>

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f8f9fa;width:100%;">
    <tr>
      <td align="center" style="padding:36px 16px 44px 16px;">
        <table role="presentation" width="580" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:580px;background-color:#ffffff;border:1px solid #dadce0;border-radius:12px;overflow:hidden;">

          <!-- Top brand bar -->
          <tr>
            <td style="padding:24px 36px;border-bottom:1px solid #f1f3f4;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td valign="middle" style="text-align:left;">
                    <table role="presentation" cellpadding="0" cellspacing="0" border="0">
                      <tr>
                        <td valign="middle" style="padding-right:10px;">
                          <img src="{_LOGO_URL}" alt="Nipuna AI" width="28" height="28" style="display:block;width:28px;height:28px;border:0;border-radius:6px;object-fit:contain;" />
                        </td>
                        <td valign="middle">
                          <span style="font-family:{_FONT_STACK};font-size:15px;font-weight:700;color:#202124;letter-spacing:-0.02em;">Nipuna AI</span>
                        </td>
                      </tr>
                    </table>
                  </td>
                  <td valign="middle" align="right">
                    <span style="display:inline-block;padding:4px 10px;border-radius:999px;background-color:{badge_bg};color:{badge_fg};font-family:{_FONT_STACK};font-size:11px;font-weight:600;letter-spacing:0.01em;">
                      {_esc(badge)}
                    </span>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Main body -->
          <tr>
            <td style="padding:32px 36px 28px 36px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                {custom_logo_html}
                <tr>
                  <td>
                    <h1 style="margin:0 0 12px 0;font-family:{_FONT_STACK};font-size:22px;font-weight:700;line-height:29px;letter-spacing:-0.02em;color:#202124;">
                      {_esc(heading)}
                    </h1>
                    <div style="margin:0 0 22px 0;font-family:{_FONT_STACK};font-size:14.5px;line-height:22px;color:#5f6368;">
                      {intro_html}
                    </div>
                  </td>
                </tr>

                <tr>
                  <td>
                    {body_html}
                  </td>
                </tr>

                {cta_block}
              </table>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td style="padding:20px 36px 24px 36px;background-color:#f8f9fa;border-top:1px solid #f1f3f4;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td style="font-family:{_FONT_STACK};font-size:11.5px;line-height:18px;color:#5f6368;">
                    {note_html}
                  </td>
                </tr>
                <tr>
                  <td style="padding-top:12px;font-family:{_FONT_STACK};font-size:11.5px;line-height:18px;color:#80868b;">
                    &copy; 2026 Nipuna AI &nbsp;&bull;&nbsp;
                    <a href="https://docs.nipunaai.in" style="color:#5f6368;text-decoration:underline;">Documentation</a> &nbsp;&bull;&nbsp;
                    <a href="https://nipunaai.in/privacy" style="color:#5f6368;text-decoration:underline;">Privacy Policy</a> &nbsp;&bull;&nbsp;
                    <a href="https://nipunaai.in/terms" style="color:#5f6368;text-decoration:underline;">Terms</a>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

        </table>
      </td>
    </tr>
  </table>
</body>
</html>"""


def render_verification_code_email(*, code: str, recipient_email: str = "") -> str:
    """Google-grade 6-digit verification code email."""
    safe_code = _esc(code)
    acct_line = (
        f" for <strong style='color:#202124;'>{_esc(recipient_email)}</strong>"
        if recipient_email
        else ""
    )
    body_html = f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f8f9fa;border:1px solid #dadce0;border-radius:10px;">
      <tr>
        <td align="center" style="padding:24px 20px;">
          <div style="font-family:{_FONT_STACK};font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:0.08em;color:#5f6368;margin-bottom:8px;">
            Verification code
          </div>
          <div style="font-family:{_MONO_STACK};font-size:34px;font-weight:700;letter-spacing:8px;color:#202124;line-height:40px;">
            {safe_code}
          </div>
          <div style="font-family:{_FONT_STACK};font-size:12px;color:#5f6368;margin-top:10px;">
            Expires in 10 minutes &nbsp;&bull;&nbsp; Single-use code
          </div>
        </td>
      </tr>
    </table>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:18px;background-color:#fef7e0;border:1px solid #f6dfa6;border-radius:8px;">
      <tr>
        <td style="padding:12px 14px;font-family:{_FONT_STACK};font-size:12.5px;line-height:19px;color:#7a4f01;">
          <strong>Security tip:</strong> Never share this code with anyone. Nipuna AI staff will never ask you for your verification code.
        </td>
      </tr>
    </table>
    """
    return render_email_shell(
        title="Verify your identity — Nipuna AI",
        preheader=f"Your Nipuna AI verification code is {code} (valid for 10 minutes).",
        badge="Account Security",
        badge_tone="blue",
        heading="Verify your identity",
        intro_html=(
            f"Enter the verification code below to confirm your identity{acct_line} on Nipuna AI."
        ),
        body_html=body_html,
        footer_note="If you did not request this verification code, you can safely ignore this email — your account remains secure.",
    )


def render_welcome_email(*, first_name: str, company_name: str, dashboard_url: str) -> str:
    """Google-grade onboarding welcome email after sign-up / workspace creation."""
    safe_first = _esc(first_name or "there")
    safe_company = _esc(company_name or "your workspace")

    features = [
        (
            "Unified AI Command Center",
            f"Your primary operations desk customized for {safe_company} to ask questions across all connected systems.",
            "#e8f0fe",
            "#1967d2",
        ),
        (
            "Zero Hallucination Financial Copilot",
            "Deterministic financial reporting, cash flow analysis, and reconciliation connected to Tally, Stripe, Razorpay, and Zoho Books.",
            "#e6f4ea",
            "#137333",
        ),
        (
            "Full Integration Ecosystem",
            "Connect Gmail, Google Drive, Slack, Jira, HubSpot, and 25+ business apps with verified permissions.",
            "#fef7e0",
            "#b06000",
        ),
        (
            "Automated Workflows",
            "Schedule recurring reports, approvals, and multi-step cross-app automations cleanly from one canvas.",
            "#f3e8fd",
            "#7627bb",
        ),
    ]

    feature_rows = ""
    for title, desc, bg, fg in features:
        feature_rows += f"""
        <tr>
          <td style="padding:10px 0;border-bottom:1px solid #f1f3f4;">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td width="32" valign="top" style="padding-top:2px;">
                  <div style="width:22px;height:22px;border-radius:6px;background-color:{bg};color:{fg};font-family:{_FONT_STACK};font-size:12px;font-weight:700;line-height:22px;text-align:center;">
                    &#10003;
                  </div>
                </td>
                <td valign="top" style="padding-left:10px;">
                  <div style="font-family:{_FONT_STACK};font-size:13.5px;font-weight:600;color:#202124;line-height:20px;">
                    {title}
                  </div>
                  <div style="font-family:{_FONT_STACK};font-size:12.5px;color:#5f6368;line-height:19px;margin-top:2px;">
                    {desc}
                  </div>
                </td>
              </tr>
            </table>
          </td>
        </tr>
        """

    body_html = f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f8f9fa;border:1px solid #dadce0;border-radius:10px;margin-bottom:18px;">
      <tr>
        <td style="padding:14px 18px;">
          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
            <tr>
              <td style="font-family:{_FONT_STACK};font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:0.06em;color:#5f6368;">
                Workspace Provisioned
              </td>
              <td align="right" style="font-family:{_FONT_STACK};font-size:12px;font-weight:600;color:#137333;">
                &#9679; Active
              </td>
            </tr>
            <tr>
              <td colspan="2" style="padding-top:4px;font-family:{_FONT_STACK};font-size:15px;font-weight:700;color:#202124;">
                {safe_company}
              </td>
            </tr>
          </table>
        </td>
      </tr>
    </table>

    <div style="font-family:{_FONT_STACK};font-size:12px;font-weight:600;text-transform:uppercase;letter-spacing:0.06em;color:#5f6368;margin-bottom:6px;">
      Recommended next steps
    </div>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
      {feature_rows}
    </table>
    """

    return render_email_shell(
        title=f"Welcome to Nipuna AI, {first_name}",
        preheader=f"Your workspace {company_name} is ready. Connect integrations and launch your Command Center.",
        badge="Welcome",
        badge_tone="green",
        heading=f"Welcome to Nipuna AI, {safe_first}",
        intro_html=(
            f"Your workspace <strong style='color:#202124;'>{safe_company}</strong> is live. "
            "Connect your business tools to start querying live financial, inbox, CRM, and operational data in seconds."
        ),
        body_html=body_html,
        cta_label="Launch Command Center",
        cta_url=dashboard_url,
        footer_note=f"You received this welcome email because you set up {company_name} on Nipuna AI.",
    )


def render_role_change_email(
    *,
    org_name: str,
    role_display: str,
    role_description: str,
    updater_name: str,
    dashboard_url: str = "https://nipunaai.in/dashboard",
    logo_html: str = "",
) -> str:
    """Google-grade workspace role-change notification email."""
    safe_org = _esc(org_name)
    safe_role = _esc(role_display)
    safe_desc = _esc(role_description)
    safe_updater = _esc(updater_name)

    body_html = f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f8f9fa;border:1px solid #dadce0;border-radius:10px;">
      <tr>
        <td style="padding:16px 18px;">
          <div style="font-family:{_FONT_STACK};font-size:11px;font-weight:600;text-transform:uppercase;letter-spacing:0.06em;color:#5f6368;margin-bottom:4px;">
            Updated Access Level
          </div>
          <div style="font-family:{_FONT_STACK};font-size:15px;font-weight:700;color:#202124;">
            {safe_role}
          </div>
          <div style="font-family:{_FONT_STACK};font-size:13px;color:#5f6368;line-height:20px;margin-top:4px;">
            {safe_desc}
          </div>
        </td>
      </tr>
    </table>
    """

    return render_email_shell(
        title=f"Your role in {org_name} has been updated — Nipuna AI",
        preheader=f"{updater_name} updated your role in {org_name} to {role_display}.",
        badge="Workspace Access",
        badge_tone="blue",
        heading=f"Role updated in {safe_org}",
        intro_html=(
            f"<strong style='color:#202124;'>{safe_updater}</strong> updated your workspace permission level in "
            f"<strong style='color:#202124;'>{safe_org}</strong>."
        ),
        body_html=body_html,
        cta_label="Open Dashboard",
        cta_url=dashboard_url,
        footer_note=f"Sent by Nipuna AI on behalf of {updater_name}. Contact your workspace administrator if you have questions.",
        custom_logo_html=logo_html,
    )


def render_alert_email(
    *,
    title: str,
    preheader: str,
    severity: Literal["warning", "critical"],
    heading: str,
    message: str,
    detail_label: str,
    detail_value: str,
    cta_label: str,
    cta_url: str,
) -> str:
    """Google-grade workspace billing / operations alert email."""
    is_crit = severity == "critical"
    box_bg = "#fce8e6" if is_crit else "#fef7e0"
    box_border = "#f6c7c4" if is_crit else "#f6dfa6"
    box_fg = "#a50e0e" if is_crit else "#7a4f01"

    body_html = f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:{box_bg};border:1px solid {box_border};border-radius:10px;">
      <tr>
        <td style="padding:16px 18px;">
          <div style="font-family:{_FONT_STACK};font-size:11px;font-weight:700;text-transform:uppercase;letter-spacing:0.06em;color:{box_fg};margin-bottom:4px;">
            {_esc(detail_label)}
          </div>
          <div style="font-family:{_FONT_STACK};font-size:16px;font-weight:700;color:{box_fg};">
            {_esc(detail_value)}
          </div>
        </td>
      </tr>
    </table>
    """

    return render_email_shell(
        title=title,
        preheader=preheader,
        badge="Action Required" if is_crit else "Billing Notice",
        badge_tone="red" if is_crit else "amber",
        heading=heading,
        intro_html=_esc(message),
        body_html=body_html,
        cta_label=cta_label,
        cta_url=cta_url,
        footer_note="You received this operational alert as a workspace administrator on Nipuna AI.",
    )
