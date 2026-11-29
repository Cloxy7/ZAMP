"""Creates a Gmail DRAFT for an approved outreach email. Never sends anything by itself —
the rep still opens Gmail and hits Send. Used by app.py's "Send" button and by send_agent.py.

Two ways to configure it:

  Deployed / server (e.g. Render) — no browser available at runtime, so use a
  refresh token obtained once ahead of time:
    1. Run `python gmail_auth_setup.py` on your own machine (it opens a browser,
       you sign in once as the Gmail account drafts should land in).
    2. Copy the three lines it prints (GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET,
       GMAIL_REFRESH_TOKEN) into Render's dashboard -> your service -> Environment.
    That's it — the server refreshes its own access token from then on, no browser needed.

  Local only — simpler, no setup script:
    1. Google Cloud Console -> new project -> enable "Gmail API".
    2. OAuth consent screen -> Create credentials -> OAuth client ID -> Desktop app.
    3. Download the JSON, save it next to this file as credentials.json.
    4. First call opens a browser to authorize; it saves token.json for next time.
    This path only works where a real browser can open, so it's not usable on Render.
"""
import base64
import os
from email.mime.text import MIMEText

SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]


class NotConfigured(RuntimeError):
    """Raised when Gmail isn't set up yet — the caller should show this message, not a stack trace."""


def _credentials():
    try:
        from google.auth.transport.requests import Request
        from google.oauth2.credentials import Credentials
    except ImportError:
        raise NotConfigured("Gmail support isn't installed. Run: pip install -r requirements-gmail.txt")

    client_id = os.getenv("GMAIL_CLIENT_ID")
    client_secret = os.getenv("GMAIL_CLIENT_SECRET")
    refresh_token = os.getenv("GMAIL_REFRESH_TOKEN")
    if client_id and client_secret and refresh_token:
        creds = Credentials(
            None, refresh_token=refresh_token, client_id=client_id, client_secret=client_secret,
            token_uri="https://oauth2.googleapis.com/token", scopes=SCOPES,
        )
        creds.refresh(Request())   # no browser needed: we already have a refresh token
        return creds

    if os.path.exists("credentials.json"):
        from google_auth_oauthlib.flow import InstalledAppFlow
        creds = None
        if os.path.exists("token.json"):
            creds = Credentials.from_authorized_user_file("token.json", SCOPES)
        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                creds.refresh(Request())
            else:
                flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
                creds = flow.run_local_server(port=0)   # needs a real browser on this machine
            with open("token.json", "w") as f:
                f.write(creds.to_json())
        return creds

    raise NotConfigured(
        "Gmail isn't configured yet. Run `python gmail_auth_setup.py` once on your own machine and add "
        "the printed GMAIL_CLIENT_ID / GMAIL_CLIENT_SECRET / GMAIL_REFRESH_TOKEN to your .env (local) or "
        "to Render's environment variables (deployed)."
    )


def create_draft(to_addr: str, subject: str, body: str) -> str:
    """Creates a Gmail draft and returns its id. Raises NotConfigured, or the Gmail API's own error —
    either way, nothing is ever sent automatically."""
    try:
        from googleapiclient.discovery import build
    except ImportError:
        raise NotConfigured("Gmail support isn't installed. Run: pip install -r requirements-gmail.txt")

    creds = _credentials()
    service = build("gmail", "v1", credentials=creds)
    message = MIMEText(body)
    message["to"] = to_addr
    message["subject"] = subject
    raw = base64.urlsafe_b64encode(message.as_bytes()).decode()
    draft = service.users().drafts().create(userId="me", body={"message": {"raw": raw}}).execute()
    return draft["id"]
