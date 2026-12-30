from __future__ import annotations

import asyncio
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import logging
import os
import smtplib
from typing import List

import httpx

from evaluations.models import InteractionEvaluationResult

logger = logging.getLogger(__name__)


def _send_email_sync(subject: str, html_body: str, to_emails: List[str]) -> None:
    smtp_host = os.getenv("SMTP_HOST", "smtp.gmail.com")
    smtp_port = int(os.getenv("SMTP_PORT", "587"))
    smtp_user = os.getenv("SMTP_USER", "").strip()
    smtp_pass = os.getenv("SMTP_PASS", "").strip()
    from_email = os.getenv("FROM_EMAIL", smtp_user).strip() or smtp_user

    if not smtp_user or not smtp_pass or not to_emails:
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = subject
    msg["From"] = from_email
    msg["To"] = ", ".join(to_emails)
    msg.attach(MIMEText(html_body, "html"))

    with smtplib.SMTP(smtp_host, smtp_port, timeout=15) as server:
        server.starttls()
        server.login(smtp_user, smtp_pass)
        server.sendmail(from_email, to_emails, msg.as_string())


async def send_critical_guardrail_alert(result: InteractionEvaluationResult) -> None:
    """Send Slack and/or email alert when an evaluation flags a critical guardrail violation."""
    critical_findings = [f for f in (result.findings or []) if f.severity == "critical"]
    if not critical_findings and not result.critical_violations:
        return

    reasons = [f.description for f in critical_findings] or list(result.critical_violations)
    campaign_label = result.campaign_name or result.campaign_id or "Unknown Campaign"

    logger.warning(
        "[EvalAlert] Critical guardrail violation on interaction_id=%s campaign=%s: %s",
        result.interaction_id,
        campaign_label,
        "; ".join(reasons),
    )

    slack_url = (
        os.getenv("EVAL_ALERT_SLACK_WEBHOOK_URL") or os.getenv("SLACK_WEBHOOK_URL") or ""
    ).strip()
    if slack_url:
        summary_lines = "\n".join(f"• {r}" for r in reasons[:5])
        payload = {
            "text": (
                f":rotating_light: *Critical Voice Guardrail Violation*\n"
                f"*Interaction:* `{result.interaction_id}`\n"
                f"*Campaign:* {campaign_label}\n"
                f"*Decision:* {result.decision}\n"
                f"*Violations:*\n{summary_lines}"
            )
        }
        try:
            async with httpx.AsyncClient(timeout=10.0) as client:
                await client.post(slack_url, json=payload)
        except Exception as exc:
            logger.warning("Failed to send Slack guardrail alert: %s", exc)

    alert_to_raw = (os.getenv("EVAL_ALERT_EMAIL_TO") or os.getenv("ADMIN_ALERT_EMAIL") or "").strip()
    to_emails = [e.strip() for e in alert_to_raw.split(",") if e.strip()]
    if to_emails:
        subject = f"[Alert] Critical Guardrail Violation — {campaign_label} ({result.interaction_id})"
        items_html = "".join(f"<li>{r}</li>" for r in reasons[:5])
        html_body = (
            f"<h3>Critical Voice Guardrail Violation Detected</h3>"
            f"<p><strong>Interaction ID:</strong> {result.interaction_id}</p>"
            f"<p><strong>Campaign:</strong> {campaign_label}</p>"
            f"<p><strong>Decision:</strong> {result.decision}</p>"
            f"<ul>{items_html}</ul>"
        )
        try:
            await asyncio.to_thread(_send_email_sync, subject, html_body, to_emails)
        except Exception as exc:
            logger.warning("Failed to send email guardrail alert: %s", exc)
