"""Sending email (sign-up confirmation, password reset). Standard library only.

Set these to send real mail through any SMTP provider (Postmark, Resend, Amazon SES, Mailgun, ...):
  SMTP_HOST, SMTP_PORT (default 587), SMTP_USER, SMTP_PASSWORD, MAIL_FROM (e.g. "RefSort <hello@refsort.app>")
Without SMTP_HOST, emails are printed to the server log instead, which is fine on your own machine.
"""
import html
import os
import re
import smtplib
import ssl
import sys
import threading
from email.message import EmailMessage

UNSUB_RE = re.compile(r"\n*Unsubscribe: (https?://\S+)\s*$")
URL_RE = re.compile(r"https?://[^\s<>\"]+")


def _html(text, unsub):
    """The same email as HTML, so links can be words: the last line becomes an "Unsubscribe" link."""
    body = html.escape(text).replace("\n", "<br>\n")
    body = URL_RE.sub(lambda m: f'<a href="{m.group(0)}">{m.group(0)}</a>', body)
    foot = f'<p style="color:#6b6b6b;font-size:13px;margin-top:24px"><a href="{html.escape(unsub)}" style="color:#6b6b6b">Unsubscribe</a></p>'
    return (f'<!doctype html><html><body style="font-family:-apple-system,Segoe UI,Helvetica,Arial,sans-serif;font-size:15px;'
            f'line-height:1.5;color:#1d1d1b">{body}{foot}</body></html>')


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
    m = UNSUB_RE.search(text)
    if m:  # a last line "Unsubscribe: <link>": an HTML part with the word as the link, and the header mail apps show a button for
        unsub, plain = m.group(1), text[:m.start()].rstrip() + "\n"
        msg["List-Unsubscribe"] = f"<{unsub}>"
        msg["List-Unsubscribe-Post"] = "List-Unsubscribe=One-Click"
        msg.set_content(plain + f"\nUnsubscribe: {unsub}\n")
        msg.add_alternative(_html(plain.rstrip(), unsub), subtype="html")
    else:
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
