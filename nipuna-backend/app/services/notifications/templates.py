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


_RESPONSIVE_CSS = """
  <style type="text/css">
    @media only screen and (max-width: 620px) {
      .email-outer-pad { padding: 16px 10px 24px 10px !important; }
      .email-header-pad { padding: 16px 20px !important; }
      .email-body-pad { padding: 24px 20px 22px 20px !important; }
      .email-footer-pad { padding: 16px 20px 20px 20px !important; }
      .email-h1 { font-size: 20px !important; line-height: 26px !important; }
      .email-otp { font-size: 28px !important; letter-spacing: 5px !important; }
      .email-cta-table { width: 100% !important; }
      .email-cta { display: block !important; width: 100% !important; text-align: center !important; box-sizing: border-box !important; }
      .email-stack-col { display: block !important; width: 100% !important; text-align: left !important; padding-top: 6px !important; }
    }
  </style>
"""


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
    """Wrap email content in a responsive Nipuna AI architectural card."""
    badge_fg_map = {
        "neutral": "#9e9e9e",
        "blue": "#cfc9c5",
        "amber": "#ed4f00",
        "red": "#ff6b6b",
        "green": "#ed4f00",
    }
    badge_fg = badge_fg_map[badge_tone]

    cta_block = ""
    if cta_label and cta_url:
        cta_block = f"""
        <tr>
          <td style="padding:24px 0 4px 0;">
            <table role="presentation" cellpadding="0" cellspacing="0" border="0" class="email-cta-table">
              <tr>
                <td style="background-color:#202020;">
                  <a href="{_esc(cta_url)}"
                     target="_blank"
                     class="email-cta"
                     style="display:inline-block;padding:13px 26px;font-family:{_MONO_STACK};font-size:12px;font-weight:600;letter-spacing:0.06em;text-transform:uppercase;line-height:18px;color:#ffffff;text-decoration:none;">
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
  {_RESPONSIVE_CSS}
</head>
<body style="margin:0;padding:0;background-color:#f2f0ee;font-family:{_FONT_STACK};-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;color:#202020;">
  <!-- Hidden inbox preview text -->
  <div style="display:none;font-size:1px;line-height:1px;max-height:0px;max-width:0px;opacity:0;overflow:hidden;mso-hide:all;">
    {_esc(preheader)}&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;
  </div>

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f2f0ee;width:100%;">
    <tr>
      <td align="center" class="email-outer-pad" style="padding:36px 16px 44px 16px;">
        <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:600px;background-color:#ffffff;border:1px solid #d2ceca;border-top:3px solid #ed4f00;">

          <!-- Dark Architectural Brand Header -->
          <tr>
            <td class="email-header-pad" style="padding:20px 32px;background-color:#141414;border-bottom:1px solid #262525;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td valign="middle" style="text-align:left;">
                    <table role="presentation" cellpadding="0" cellspacing="0" border="0">
                      <tr>
                        <td valign="middle" style="padding-right:10px;">
                          <img src="{_LOGO_URL}" alt="Nipuna AI" width="22" height="22" style="display:block;width:22px;height:22px;border:0;object-fit:contain;" />
                        </td>
                        <td valign="middle">
                          <span style="font-family:{_MONO_STACK};font-size:12.5px;font-weight:700;color:#ffffff;letter-spacing:0.08em;text-transform:uppercase;">NIPUNA AI</span>
                        </td>
                      </tr>
                    </table>
                  </td>
                  <td valign="middle" align="right">
                    <span style="font-family:{_MONO_STACK};font-size:10.5px;font-weight:600;color:{badge_fg};letter-spacing:0.08em;text-transform:uppercase;">
                      {_esc(badge)}
                    </span>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Main body -->
          <tr>
            <td class="email-body-pad" style="padding:34px 32px 30px 32px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                {custom_logo_html}
                <tr>
                  <td>
                    <h1 class="email-h1" style="margin:0 0 10px 0;font-family:{_FONT_STACK};font-size:24px;font-weight:700;line-height:30px;letter-spacing:-0.025em;color:#202020;">
                      {_esc(heading)}
                    </h1>
                    <div style="margin:0 0 22px 0;font-family:{_FONT_STACK};font-size:14px;line-height:22px;color:#616060;">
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
            <td class="email-footer-pad" style="padding:20px 32px 24px 32px;background-color:#faf9f7;border-top:1px solid #e5e2de;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td style="font-family:{_FONT_STACK};font-size:11.5px;line-height:18px;color:#6d6b68;">
                    {note_html}
                  </td>
                </tr>
                <tr>
                  <td style="padding-top:10px;font-family:{_MONO_STACK};font-size:11px;line-height:18px;color:#8f8c89;">
                    &copy; 2026 NIPUNA AI &nbsp;&bull;&nbsp;
                    <a href="https://nipunaai.in/documentation" style="color:#616060;text-decoration:underline;">Documentation</a> &nbsp;&bull;&nbsp;
                    <a href="https://nipunaai.in/privacy" style="color:#616060;text-decoration:underline;">Privacy Policy</a> &nbsp;&bull;&nbsp;
                    <a href="https://nipunaai.in/terms" style="color:#616060;text-decoration:underline;">Terms</a>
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
    """Responsive Nipuna AI 6-digit verification code email."""
    safe_code = _esc(code)
    acct_line = (
        f" for <strong style='color:#202020;'>{_esc(recipient_email)}</strong>"
        if recipient_email
        else ""
    )
    body_html = f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#faf9f7;border:1px solid #d2ceca;border-left:3px solid #ed4f00;">
      <tr>
        <td align="center" style="padding:24px 18px;">
          <div style="font-family:{_MONO_STACK};font-size:10.5px;font-weight:600;text-transform:uppercase;letter-spacing:0.1em;color:#6d6b68;margin-bottom:8px;">
            VERIFICATION CODE
          </div>
          <div class="email-otp" style="font-family:{_MONO_STACK};font-size:34px;font-weight:700;letter-spacing:8px;color:#202020;line-height:40px;">
            {safe_code}
          </div>
          <div style="font-family:{_MONO_STACK};font-size:11px;color:#6d6b68;margin-top:10px;text-transform:uppercase;letter-spacing:0.05em;">
            Expires in 10 minutes &nbsp;&bull;&nbsp; Single-use code
          </div>
        </td>
      </tr>
    </table>
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="margin-top:16px;background-color:#faf9f7;border:1px solid #e5e2de;">
      <tr>
        <td style="padding:12px 14px;font-family:{_FONT_STACK};font-size:12.5px;line-height:19px;color:#616060;">
          <strong style="color:#202020;">Security note:</strong> Never share this code with anyone. Nipuna AI staff will never ask you for your verification code.
        </td>
      </tr>
    </table>
    """
    return render_email_shell(
        title="Verify your identity — Nipuna AI",
        preheader=f"Your Nipuna AI verification code is {code} (valid for 10 minutes).",
        badge="Account Security",
        badge_tone="neutral",
        heading="Verify your identity",
        intro_html=(
            f"Enter the verification code below to confirm your identity{acct_line} on Nipuna AI."
        ),
        body_html=body_html,
        footer_note="If you did not request this verification code, you can safely ignore this email — your account remains secure.",
    )


def render_welcome_email(*, first_name: str, company_name: str, dashboard_url: str) -> str:
    """Nipuna AI architectural onboarding welcome email (zero emojis/cheap icons)."""
    safe_first = _esc(first_name or "there")
    safe_company = _esc(company_name or "your workspace")

    features = [
        (
            "01",
            "Unified AI Command Center",
            f"Your primary operations desk customized for {safe_company} to ask questions across all connected systems.",
        ),
        (
            "02",
            "Zero Hallucination Financial Copilot",
            "Deterministic financial reporting, cash flow analysis, and reconciliation connected to Tally, Stripe, Razorpay, and Zoho Books.",
        ),
        (
            "03",
            "Full Integration Ecosystem",
            "Connect Gmail, Google Drive, Slack, Jira, HubSpot, and 25+ business apps with verified permissions.",
        ),
        (
            "04",
            "Automated Workflows",
            "Schedule recurring reports, approvals, and multi-step cross-app automations cleanly from one canvas.",
        ),
    ]

    feature_rows = ""
    for idx, (num, title, desc) in enumerate(features):
        border_style = "border-bottom:1px solid #eceae6;" if idx < len(features) - 1 else ""
        feature_rows += f"""
        <tr>
          <td style="padding:13px 0;{border_style}">
            <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
              <tr>
                <td width="34" valign="top" style="padding-top:2px;font-family:{_MONO_STACK};font-size:11px;font-weight:700;letter-spacing:0.06em;color:#ed4f00;">
                  {num}
                </td>
                <td valign="top">
                  <div style="font-family:{_FONT_STACK};font-size:13.5px;font-weight:600;color:#202020;line-height:20px;">
                    {title}
                  </div>
                  <div style="font-family:{_FONT_STACK};font-size:12.5px;color:#616060;line-height:19px;margin-top:2px;">
                    {desc}
                  </div>
                </td>
              </tr>
            </table>
          </td>
        </tr>
        """

    preheader = f"Your workspace {company_name} is ready. Connect integrations and launch your Command Center."
    footer_note = f"You received this welcome email because you set up {company_name} on Nipuna AI."

    return f"""<!DOCTYPE html>
<html lang="en" xmlns="http://www.w3.org/1999/xhtml">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <meta http-equiv="X-UA-Compatible" content="IE=edge" />
  <title>{_esc(f"Welcome to Nipuna AI, {first_name}")}</title>
  {_RESPONSIVE_CSS}
</head>
<body style="margin:0;padding:0;background-color:#f2f0ee;font-family:{_FONT_STACK};-webkit-font-smoothing:antialiased;-moz-osx-font-smoothing:grayscale;color:#202020;">
  <div style="display:none;font-size:1px;line-height:1px;max-height:0px;max-width:0px;opacity:0;overflow:hidden;mso-hide:all;">
    {_esc(preheader)}&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;&nbsp;&zwnj;
  </div>

  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#f2f0ee;width:100%;">
    <tr>
      <td align="center" class="email-outer-pad" style="padding:36px 16px 44px 16px;">
        <table role="presentation" width="600" cellpadding="0" cellspacing="0" border="0" style="width:100%;max-width:600px;background-color:#ffffff;border:1px solid #d2ceca;border-top:3px solid #ed4f00;">

          <!-- Dark Architectural Brand Header -->
          <tr>
            <td class="email-header-pad" style="padding:20px 32px;background-color:#141414;border-bottom:1px solid #262525;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td valign="middle" style="text-align:left;">
                    <table role="presentation" cellpadding="0" cellspacing="0" border="0">
                      <tr>
                        <td valign="middle" style="padding-right:10px;">
                          <img src="{_LOGO_URL}" alt="Nipuna AI" width="22" height="22" style="display:block;width:22px;height:22px;border:0;object-fit:contain;" />
                        </td>
                        <td valign="middle">
                          <span style="font-family:{_MONO_STACK};font-size:12.5px;font-weight:700;color:#ffffff;letter-spacing:0.08em;text-transform:uppercase;">NIPUNA AI</span>
                        </td>
                      </tr>
                    </table>
                  </td>
                  <td valign="middle" align="right">
                    <span style="font-family:{_MONO_STACK};font-size:10.5px;font-weight:600;color:#9e9e9e;letter-spacing:0.08em;text-transform:uppercase;">
                      WORKSPACE READY
                    </span>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Main Body -->
          <tr>
            <td class="email-body-pad" style="padding:34px 32px 30px 32px;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td>
                    <h1 class="email-h1" style="margin:0 0 10px 0;font-family:{_FONT_STACK};font-size:24px;font-weight:700;line-height:30px;letter-spacing:-0.025em;color:#202020;">
                      Welcome to Nipuna AI, {safe_first}
                    </h1>
                    <p style="margin:0 0 24px 0;font-family:{_FONT_STACK};font-size:14px;line-height:22px;color:#616060;">
                      Your workspace <strong style="color:#202020;">{safe_company}</strong> is live. Connect your business tools to query live financial, inbox, CRM, and operational data in seconds.
                    </p>
                  </td>
                </tr>

                <!-- Provisioned Workspace Card -->
                <tr>
                  <td style="padding-bottom:24px;">
                    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#faf9f7;border:1px solid #d2ceca;border-left:3px solid #ed4f00;">
                      <tr>
                        <td style="padding:14px 18px;">
                          <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                            <tr>
                              <td style="font-family:{_MONO_STACK};font-size:10.5px;font-weight:600;text-transform:uppercase;letter-spacing:0.08em;color:#6d6b68;">
                                WORKSPACE PROVISIONED
                              </td>
                              <td align="right" style="font-family:{_MONO_STACK};font-size:10.5px;font-weight:700;text-transform:uppercase;letter-spacing:0.08em;color:#ed4f00;">
                                ACTIVE
                              </td>
                            </tr>
                            <tr>
                              <td colspan="2" style="padding-top:6px;font-family:{_FONT_STACK};font-size:15.5px;font-weight:700;color:#202020;">
                                {safe_company}
                              </td>
                            </tr>
                          </table>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>

                <!-- Numbered Next Steps -->
                <tr>
                  <td>
                    <div style="font-family:{_MONO_STACK};font-size:10.5px;font-weight:600;text-transform:uppercase;letter-spacing:0.08em;color:#6d6b68;padding-bottom:6px;border-bottom:1px solid #d2ceca;">
                      RECOMMENDED NEXT STEPS
                    </div>
                    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                      {feature_rows}
                    </table>
                  </td>
                </tr>

                <!-- CTA Button -->
                <tr>
                  <td style="padding:26px 0 4px 0;">
                    <table role="presentation" cellpadding="0" cellspacing="0" border="0" class="email-cta-table">
                      <tr>
                        <td style="background-color:#202020;">
                          <a href="{_esc(dashboard_url)}"
                             target="_blank"
                             class="email-cta"
                             style="display:inline-block;padding:13px 26px;font-family:{_MONO_STACK};font-size:12px;font-weight:600;letter-spacing:0.06em;text-transform:uppercase;line-height:18px;color:#ffffff;text-decoration:none;">
                            Launch Command Center
                          </a>
                        </td>
                      </tr>
                    </table>
                  </td>
                </tr>
              </table>
            </td>
          </tr>

          <!-- Footer -->
          <tr>
            <td class="email-footer-pad" style="padding:20px 32px 24px 32px;background-color:#faf9f7;border-top:1px solid #e5e2de;">
              <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0">
                <tr>
                  <td style="font-family:{_FONT_STACK};font-size:11.5px;line-height:18px;color:#6d6b68;">
                    {_esc(footer_note)}
                  </td>
                </tr>
                <tr>
                  <td style="padding-top:10px;font-family:{_MONO_STACK};font-size:11px;line-height:18px;color:#8f8c89;">
                    &copy; 2026 NIPUNA AI &nbsp;&bull;&nbsp;
                    <a href="https://nipunaai.in/documentation" style="color:#616060;text-decoration:underline;">Documentation</a> &nbsp;&bull;&nbsp;
                    <a href="https://nipunaai.in/privacy" style="color:#616060;text-decoration:underline;">Privacy Policy</a> &nbsp;&bull;&nbsp;
                    <a href="https://nipunaai.in/terms" style="color:#616060;text-decoration:underline;">Terms</a>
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
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#faf9f7;border:1px solid #d2ceca;border-left:3px solid #ed4f00;">
      <tr>
        <td style="padding:16px 18px;">
          <div style="font-family:{_MONO_STACK};font-size:10.5px;font-weight:600;text-transform:uppercase;letter-spacing:0.08em;color:#6d6b68;margin-bottom:4px;">
            UPDATED ACCESS LEVEL
          </div>
          <div style="font-family:{_FONT_STACK};font-size:15.5px;font-weight:700;color:#202020;">
            {safe_role}
          </div>
          <div style="font-family:{_FONT_STACK};font-size:13px;color:#616060;line-height:20px;margin-top:4px;">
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
    accent_color = "#c5221f" if is_crit else "#ed4f00"
    box_fg = "#a50e0e" if is_crit else "#202020"

    body_html = f"""
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0" border="0" style="background-color:#faf9f7;border:1px solid #d2ceca;border-left:3px solid {accent_color};">
      <tr>
        <td style="padding:16px 18px;">
          <div style="font-family:{_MONO_STACK};font-size:10.5px;font-weight:600;text-transform:uppercase;letter-spacing:0.08em;color:#6d6b68;margin-bottom:4px;">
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
