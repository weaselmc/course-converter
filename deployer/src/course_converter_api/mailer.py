"""Verification-code email delivery — pluggable backends.

The point of the email is to PROVE the recipient controls the mailbox (valid
address + person has access). We send a one-time sign-in code to it.

Backends (MAIL_BACKEND):
  log      -> write the code to the app log (dev/test; NO real email sent)
  smtp     -> SMTP_HOST / SMTP_PORT / SMTP_USER / SMTP_PASS / SMTP_FROM
  sendgrid -> SENDGRID_KEY / SENDGRID_FROM

The default is "log" so the flow can be developed and verified without any
email credentials; flip MAIL_BACKEND to "smtp" or "sendgrid" and supply the
credentials to go live.
"""
from __future__ import annotations

import logging

from .config import settings

log = logging.getLogger("course_converter.mailer")


def _code_text(code: str, ttl_seconds: int) -> str:
    mins = max(1, ttl_seconds // 60)
    return (
        "Hi,\n\n"
        "Use this one-time code to sign in to the Course Converter:\n\n"
        f"      {code}\n\n"
        f"It expires in about {mins} minute(s). Enter it on the sign-in page.\n"
        "If you didn't ask for this, you can safely ignore this email.\n\n"
        "— Course Converter (TAFE)\n"
    )


def send_verification_email(to_email: str, code: str) -> None:
    """Send the verification code to ``to_email`` via the configured backend.

    Raises on delivery failure (the caller should surface a generic error and
    NOT reveal the code).
    """
    backend = (settings.mail_backend or "log").strip().lower()
    ttl = settings.login_code_ttl_seconds
    if backend == "smtp":
        _send_smtp(to_email, code, ttl)
    elif backend == "sendgrid":
        _send_sendgrid(to_email, code, ttl)
    elif backend == "mailgun":
        _send_mailgun(to_email, code, ttl)
    else:
        _send_log(to_email, code, ttl)


def _send_log(to: str, code: str, ttl: int) -> None:
    # Dev/test backend: surface the code so the flow can be verified end-to-end
    # without any email infrastructure. In production this is NOT used.
    log.warning("[mailer:log] code for %s = %s (ttl=%ss) — LOG backend, not real email", to, code, ttl)
    print(f"[mailer:log] To={to} code={code} ttl={ttl}s (LOG backend — not sent)", flush=True)


def _send_smtp(to: str, code: str, ttl: int) -> None:
    import smtplib
    from email.message import EmailMessage

    if not settings.smtp_host:
        raise RuntimeError("SMTP_HOST is not set")
    msg = EmailMessage()
    msg["From"] = settings.smtp_from or "Course Converter <no-reply@nmtafe.wa.edu.au>"
    msg["To"] = to
    msg["Subject"] = "Your Course Converter sign-in code"
    msg.set_content(_code_text(code, ttl))
    port = settings.smtp_port or 587
    with smtplib.SMTP(settings.smtp_host, port, timeout=30) as s:
        if settings.smtp_use_tls:
            s.starttls()
        if settings.smtp_user:
            s.login(settings.smtp_user, settings.smtp_pass)
        s.send_message(msg)
    log.info("[mailer:smtp] sent code to %s", to)


def _send_sendgrid(to: str, code: str, ttl: int) -> None:
    import json
    import urllib.request

    if not settings.sendgrid_key:
        raise RuntimeError("SENDGRID_KEY is not set")
    payload = {
        "personalizations": [{"to": [{"email": to}], "subject": "Your Course Converter sign-in code"}],
        "from": {"email": settings.sendgrid_from or "no-reply@nmtafe.wa.edu.au"},
        "content": [{"type": "text/plain", "value": _code_text(code, ttl)}],
    }
    req = urllib.request.Request(
        "https://api.sendgrid.com/v3/mail/send",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {settings.sendgrid_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        resp.read()
    log.info("[mailer:sendgrid] sent code to %s", to)


def _send_mailgun(to: str, code: str, ttl: int) -> None:
    import base64
    import urllib.parse
    import urllib.request

    if not settings.mailgun_key or not settings.mailgun_domain:
        raise RuntimeError("MAILGUN_KEY / MAILGUN_DOMAIN are not set")
    from_addr = settings.mailgun_from or f"Course Converter <you@{settings.mailgun_domain}>"
    form = urllib.parse.urlencode(
        {
            "from": from_addr,
            "to": to,
            "subject": "Your Course Converter sign-in code",
            "text": _code_text(code, ttl),
        }
    ).encode("utf-8")
    auth = base64.b64encode(f"api:{settings.mailgun_key}".encode("utf-8")).decode("ascii")
    url = f"https://api.mailgun.net/v3/{settings.mailgun_domain}/messages"
    req = urllib.request.Request(
        url,
        data=form,
        headers={
            "Authorization": f"Basic {auth}",
            "Content-Type": "application/x-www-form-urlencoded",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        body = resp.read().decode("utf-8", "replace")
        if resp.status >= 400:
            raise RuntimeError(f"Mailgun error {resp.status}: {body[:200]}")
    log.info("[mailer:mailgun] sent code to %s via %s", to, settings.mailgun_domain)
