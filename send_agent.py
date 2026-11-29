"""
Send Agent — a CLI companion to the same "Send" feature now built into ZAMP's web
app (app.py). Use this when you want to send from the terminal instead of the
Dashboard, or against a runs.db you've copied down from a deployment.

Why this exists
----------------
ZAMP's pipeline (see PROCESS_MAP.md) deliberately never collects or stores a
prospect's email address — that's a compliance choice, not an oversight. So
this agent can't just read runs.db and blast emails. Instead:

  1. It reads every run from ZAMP's SQLite db where a human already approved
     or edited the draft (review in {"approved", "edited"}).
  2. It skips anything already sent (shared with the web app's own tracking,
     via the `agent_sends` table db.py creates).
  3. For each one, YOU (the rep) type in the prospect's real email address
     at send time. Nothing is guessed or looked up automatically.
  4. It creates a Gmail DRAFT (not a sent message) in your own Gmail account,
     using the subject/body ZAMP produced, via gmail_sender.py (same module
     app.py's "Send" button uses). You still hit "Send" yourself in Gmail.
     If Gmail/OAuth isn't set up, use --eml instead to write a .eml file you
     can double-click to open as a new email in any mail client.

Setup
-----
pip install -r requirements-gmail.txt
See gmail_sender.py's docstring for the one-time Gmail OAuth setup (local
credentials.json, or GMAIL_CLIENT_ID/SECRET/REFRESH_TOKEN env vars for a
deployed server). Without that setup, just use --eml and skip Gmail entirely.

Usage
-----
  python send_agent.py list                  # show approved drafts not yet sent
  python send_agent.py send <run_id>          # interactive: asks for email, sends as Gmail draft
  python send_agent.py send <run_id> --to someone@company.com
  python send_agent.py send <run_id> --to someone@company.com --eml   # write .eml instead of Gmail
  python send_agent.py history                # everything this agent has already handled
"""
import argparse
import json
import os
import sqlite3
import sys
import time
from email.mime.text import MIMEText

import gmail_sender

DB_PATH = os.getenv("ZAMP_DB_PATH", "runs.db")


def _conn():
    if not os.path.exists(DB_PATH):
        sys.exit(f"Can't find ZAMP's database at '{DB_PATH}'. Run ZAMP at least once first, "
                  f"or set ZAMP_DB_PATH to point at it.")
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    # Our own sidecar table. Separate from ZAMP's schema so this agent can
    # never corrupt or depend on ZAMP's internals beyond reading `runs`.
    conn.executescript("""
    CREATE TABLE IF NOT EXISTS agent_sends (
      run_id INTEGER PRIMARY KEY,
      ts REAL,
      recipient TEXT,
      mode TEXT,        -- 'gmail_draft' or 'eml'
      status TEXT        -- 'ok' or an error message
    );
    """)
    return conn


def _eligible_runs(conn):
    """Approved/edited runs that have a usable draft and haven't been sent yet."""
    rows = conn.execute("""
        SELECT id, ts, name, company, review, result
        FROM runs
        WHERE review IN ('approved', 'edited')
          AND id NOT IN (SELECT run_id FROM agent_sends WHERE status = 'ok')
        ORDER BY ts DESC
    """).fetchall()
    out = []
    for r in rows:
        try:
            result = json.loads(r["result"])
        except (TypeError, ValueError):
            continue
        if not result.get("subject") or not result.get("body"):
            continue  # no draft to send (e.g. stopped / needs attention runs)
        out.append({
            "id": r["id"], "ts": r["ts"], "name": r["name"], "company": r["company"],
            "review": r["review"], "subject": result["subject"], "body": result["body"],
        })
    return out


def cmd_list(_args):
    conn = _conn()
    runs = _eligible_runs(conn)
    if not runs:
        print("Nothing to send: no approved/edited drafts, or everything's already been sent.")
        return
    print(f"{'ID':<5} {'Name':<20} {'Company':<20} {'Review':<10} Subject")
    for r in runs:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["ts"]))
        print(f"{r['id']:<5} {r['name']:<20} {r['company']:<20} {r['review']:<10} {r['subject']}")


def _get_run(conn, run_id):
    for r in _eligible_runs(conn):
        if r["id"] == run_id:
            return r
    return None


def _write_eml(run, to_addr):
    message = MIMEText(run["body"])
    message["to"] = to_addr
    message["subject"] = run["subject"]
    fname = f"draft_{run['id']}_{run['name'].replace(' ', '_')}.eml"
    with open(fname, "wb") as f:
        f.write(message.as_bytes())
    return fname


def cmd_send(args):
    conn = _conn()
    run = _get_run(conn, args.run_id)
    if not run:
        sys.exit(f"Run {args.run_id} isn't an approved/edited draft, or it's already been sent. "
                  f"Run 'python send_agent.py list' to see what's eligible.")

    to_addr = args.to or input(f"Email address for {run['name']} ({run['company']}): ").strip()
    if not to_addr or "@" not in to_addr:
        sys.exit("That doesn't look like an email address. Nothing sent.")

    print(f"\nSubject: {run['subject']}\n---\n{run['body']}\n---")
    if not args.yes:
        confirm = input(f"Create {'a .eml file' if args.eml else 'a Gmail DRAFT (not sent)'} "
                         f"to {to_addr}? [y/N] ").strip().lower()
        if confirm != "y":
            print("Cancelled.")
            return

    try:
        if args.eml:
            path = _write_eml(run, to_addr)
            print(f"Wrote {path} — open it in your mail client, review, and hit send yourself.")
            mode, status = "eml", "ok"
        else:
            draft_id = gmail_sender.create_draft(to_addr, run["subject"], run["body"])
            print(f"Created Gmail draft {draft_id} in your Drafts folder. Nothing was sent — "
                  f"open Gmail to review and send it yourself.")
            mode, status = "gmail_draft", "ok"
    except gmail_sender.NotConfigured as e:
        sys.exit(f"{e}\nOr re-run with --eml to skip Gmail entirely.")
    except SystemExit:
        raise
    except Exception as e:
        mode, status = args.eml and "eml" or "gmail_draft", f"error: {e}"
        print(f"Failed: {e}")

    conn.execute(
        "INSERT OR REPLACE INTO agent_sends (run_id, ts, recipient, mode, status) VALUES (?, ?, ?, ?, ?)",
        (run["id"], time.time(), to_addr, mode, status),
    )
    conn.commit()


def cmd_history(_args):
    conn = _conn()
    rows = conn.execute("""
        SELECT a.run_id, a.ts, a.recipient, a.mode, a.status, r.name, r.company
        FROM agent_sends a JOIN runs r ON r.id = a.run_id
        ORDER BY a.ts DESC
    """).fetchall()
    if not rows:
        print("No drafts have been sent through this agent yet.")
        return
    for r in rows:
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(r["ts"]))
        print(f"[{when}] run {r['run_id']} {r['name']} ({r['company']}) -> {r['recipient']} "
              f"via {r['mode']}: {r['status']}")


def main():
    p = argparse.ArgumentParser(description="Send ZAMP's approved drafts out as Gmail drafts (or .eml files).")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("list", help="Show approved/edited drafts not yet sent").set_defaults(func=cmd_list)

    sp = sub.add_parser("send", help="Create a Gmail draft (or .eml) for one approved run")
    sp.add_argument("run_id", type=int)
    sp.add_argument("--to", help="Recipient email (otherwise you'll be prompted)")
    sp.add_argument("--eml", action="store_true", help="Write a .eml file instead of using Gmail")
    sp.add_argument("--yes", action="store_true", help="Skip the confirmation prompt")
    sp.set_defaults(func=cmd_send)

    sub.add_parser("history", help="Everything this agent has sent so far").set_defaults(func=cmd_history)

    args = p.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
