"""Email delivery via SMTP."""
from __future__ import annotations

import logging
import smtplib
from datetime import datetime
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from typing import Optional

logger = logging.getLogger(__name__)

HTML_TEMPLATE = """\
<!DOCTYPE html>
<html>
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<style>
  body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Arial, sans-serif;
         max-width: 600px; margin: 0 auto; padding: 16px; color: #1a1a1a; }}
  h1 {{ font-size: 18px; margin-bottom: 4px; }}
  .meta {{ color: #666; font-size: 13px; margin-bottom: 16px; }}
  hr {{ border: none; border-top: 1px solid #ddd; margin: 16px 0; }}
  .brief {{ font-size: 15px; line-height: 1.6; white-space: pre-wrap; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
  th {{ background: #f5f5f5; padding: 6px 8px; text-align: left; }}
  td {{ padding: 6px 8px; border-top: 1px solid #eee; }}
  .positive {{ color: #16a34a; }}
  .negative {{ color: #dc2626; }}
  .footer {{ font-size: 12px; color: #999; margin-top: 16px; }}
</style>
</head>
<body>
<h1>[Portfolio Intel] {run_type_label} — {date_str}</h1>
<div class="meta">
  Model: {model_used} &nbsp;|&nbsp;
  Total: ${total_value:,.2f} &nbsp;|&nbsp;
  Cash: ${cash_available:,.2f}
</div>
<hr>
<div class="brief">{synthesis_html}</div>
<hr>
<h3>Positions</h3>
<table>
<tr><th>Symbol</th><th>Value</th><th>P/L %</th><th>Theme</th></tr>
{positions_rows}
</table>
<hr>
<div class="footer">
  <a href="http://{dashboard_url}:5000">View full brief on dashboard</a>
</div>
</body>
</html>
"""


def _pl_class(pct: Optional[float]) -> str:
    if pct is None:
        return ""
    return "positive" if pct >= 0 else "negative"


def _format_positions_html(positions: list[dict]) -> str:
    rows = []
    for p in positions:
        pct = p.get("gain_loss_pct")
        pct_str = f"{pct:+.1f}%" if pct is not None else "N/A"
        cls = _pl_class(pct)
        rows.append(
            f'<tr><td><b>{p["symbol"]}</b></td>'
            f'<td>${p["current_value"]:,.2f}</td>'
            f'<td class="{cls}">{pct_str}</td>'
            f'<td>{p.get("theme") or "—"}</td></tr>'
        )
    return "\n".join(rows)


def send_brief(
    brief: dict,
    smtp_host: str,
    smtp_port: int,
    smtp_user: str,
    smtp_pass: str,
    email_to: str,
    dashboard_url: str = "localhost",
    dry_run: bool = False,
) -> None:
    """
    Send brief via SMTP. If dry_run=True, prints HTML to stdout instead.

    Args:
        brief: Brief dict with synthesis, portfolio_snapshot, etc.
        smtp_host / smtp_port / smtp_user / smtp_pass: SMTP credentials.
        email_to: Destination email address.
        dashboard_url: Local IP or hostname for dashboard link.
        dry_run: If True, print HTML to stdout instead of sending.
    """
    run_type = brief.get("run_type", "brief")
    run_type_label = {"premarket": "Pre-Market Brief", "intraday": "Midday Update", "eod": "EOD Brief"}.get(run_type, "Brief")

    ts = brief.get("timestamp", "")
    try:
        dt = datetime.fromisoformat(ts)
        date_str = dt.strftime("%b %d, %Y")
    except Exception:
        date_str = ts[:10] if ts else "Unknown"

    portfolio = brief.get("portfolio_snapshot", {})
    positions = portfolio.get("positions", [])

    synthesis_raw = brief.get("synthesis", "")
    # Convert newlines to HTML paragraphs
    synthesis_html = synthesis_raw.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")

    html_body = HTML_TEMPLATE.format(
        run_type_label=run_type_label,
        date_str=date_str,
        model_used=brief.get("model_used", "Unknown"),
        total_value=portfolio.get("total_value", 0),
        cash_available=portfolio.get("available_cash", 0),
        synthesis_html=synthesis_html,
        positions_rows=_format_positions_html(positions),
        dashboard_url=dashboard_url,
    )

    subject = f"[Portfolio Intel] {run_type_label} — {date_str}"

    if dry_run:
        print(f"\n{'='*60}")
        print(f"Subject: {subject}")
        print(f"To: {email_to}")
        print(f"{'='*60}")
        print(html_body)
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = smtp_user if "@" in smtp_user else email_to
    msg["To"] = email_to

    # Plain text fallback
    plain = f"{run_type_label} — {date_str}\n\n{synthesis_raw}"
    msg.attach(MIMEText(plain, "plain"))
    msg.attach(MIMEText(html_body, "html"))

    try:
        with smtplib.SMTP(smtp_host, smtp_port) as server:
            server.ehlo()
            server.starttls()
            server.login(smtp_user, smtp_pass)
            server.sendmail(smtp_user if "@" in smtp_user else email_to, email_to, msg.as_string())
        logger.info("Brief emailed to %s", email_to)
    except Exception as e:
        logger.error("Failed to send email: %s", e)
        raise
