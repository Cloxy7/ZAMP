"""Run this ONCE, locally, to authorize Gmail for the deployed app (e.g. on Render).

Render has no browser to complete an interactive OAuth flow, so instead you do the
one-time authorization here, on your own machine, and hand the server a long-lived
refresh token instead.

Before running this:
  1. https://console.cloud.google.com/ -> new project -> enable "Gmail API".
  2. OAuth consent screen -> Create credentials -> OAuth client ID -> Desktop app.
  3. Download the JSON, save it next to this file as credentials.json.
  4. pip install -r requirements-gmail.txt

Then:  python gmail_auth_setup.py
A browser opens; sign in as the Gmail account you want drafts to land in, approve
access, and this prints three values — paste them into Render's dashboard under
your service -> Environment (and into your local .env if you want the web app to
use Gmail locally too, instead of the credentials.json/token.json file flow).
"""
from google_auth_oauthlib.flow import InstalledAppFlow

SCOPES = ["https://www.googleapis.com/auth/gmail.compose"]

if __name__ == "__main__":
    flow = InstalledAppFlow.from_client_secrets_file("credentials.json", SCOPES)
    creds = flow.run_local_server(port=0)
    print("\nAdd these three to Render -> your service -> Environment (and/or your local .env):\n")
    print(f"GMAIL_CLIENT_ID={creds.client_id}")
    print(f"GMAIL_CLIENT_SECRET={creds.client_secret}")
    print(f"GMAIL_REFRESH_TOKEN={creds.refresh_token}")
    print("\nNobody else needs credentials.json or token.json after this — keep them out of git.")
