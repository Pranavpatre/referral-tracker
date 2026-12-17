"""Sending email (sign-up confirmation, password reset). Standard library only.

Set these to send real mail through any SMTP provider (Postmark, Resend, Amazon SES, Mailgun, ...):
  SMTP_HOST, SMTP_PORT (default 587), SMTP_USER, SMTP_PASSWORD, MAIL_FROM (e.g. "RefSort <hello@refsort.app>")
Without SMTP_HOST, emails are printed to the server log instead, which is fine on your own machine.
"""
import os
import smtplib
import ssl
import sys
import threading
from email.message import EmailMessage


def configured():
    return bool(os.environ.get("SMTP_HOST"))


def _send(to, subject, text, reply_to=""):
    """True if the mail server took it (or there's none set and it went to the log)."""
    msg = EmailMessage()
    msg["From"] = os.environ.get("MAIL_FROM", "RefSort <no-reply@localhost>")
    msg["To"] = to
    msg["Subject"] = subject
    if reply_to:
        msg["Reply-To"] = reply_to
    msg.set_content(text)
    if not configured():
        sys.stderr.write(f"\n--- email (SMTP_HOST not set, not sent) ---\nTo: {to}\nSubject: {subject}\n\n{text}\n---\n")
        return True
    port = int(os.environ.get("SMTP_PORT", "587"))
    try:
        if port == 465:
            server = smtplib.SMTP_SSL(os.environ["SMTP_HOST"], port, context=ssl.create_default_context(), timeout=20)
        else:
            server = smtplib.SMTP(os.environ["SMTP_HOST"], port, timeout=20)
            server.starttls(context=ssl.create_default_context())
        with server:
            if os.environ.get("SMTP_USER"):
                server.login(os.environ["SMTP_USER"], os.environ.get("SMTP_PASSWORD", ""))
            server.send_message(msg)
        return True
    except Exception as ex:  # never break a page because mail is down; the log shows it
        sys.stderr.write(f"email to {to.split('@')[-1]} failed: {ex}\n")
        return False


def send(to, subject, text):
    """Send in the background so a slow mail server never holds up the page."""
    threading.Thread(target=_send, args=(to, subject, text), daemon=True).start()


def send_now(to, subject, text, reply_to=""):
    """Send while the person waits, so they can be told if it didn't go."""
    return _send(to, subject, text, reply_to)
