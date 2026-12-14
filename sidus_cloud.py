#!/usr/bin/env python3
"""SIDUS pending-assessment report, sent to Telegram.

This is the cloud version. It reads the login and Telegram settings from
environment variables, so it can run on a free GitHub Actions runner.

For a local test it falls back to credentials.json and telegram.json in this
folder.

Run: python sidus_cloud.py
"""

import http.cookiejar
import json
import os
import sys
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://server.sidus.net/api"
HERE = os.path.dirname(os.path.abspath(__file__))
IST = timezone(timedelta(hours=5, minutes=30))


def setting(env_name, file_name, key):
    value = os.environ.get(env_name, "").strip()
    if value:
        return value
    path = os.path.join(HERE, file_name)
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as handle:
            return (json.load(handle) or {}).get(key, "")
    return ""


def opener():
    jar = http.cookiejar.CookieJar()
    return urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))


# The SIDUS server refuses requests without a browser User-Agent.
UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36"
HEADERS = {
    "User-Agent": UA,
    "Accept": "*/*",
    "Origin": "https://www.sidus.net",
    "Referer": "https://www.sidus.net/",
}


def post_json(web, url, payload):
    body = json.dumps(payload).encode()
    headers = dict(HEADERS, **{"Content-Type": "application/json"})
    req = urllib.request.Request(url, data=body, headers=headers)
    with web.open(req, timeout=60) as res:
        return json.loads(res.read() or b"{}")


def get_json(web, url):
    with web.open(urllib.request.Request(url, headers=HEADERS), timeout=60) as res:
        return json.loads(res.read())


def due_date(value):
    """Due date in India time, or None."""
    if not value:
        return None
    try:
        stamp = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return stamp.astimezone(IST).date()


def build_report(items):
    today = datetime.now(IST).date()
    lines = ["SIDUS pending assessments", ""]
    lines.append("Time: " + datetime.now(IST).strftime("%a, %d %b %Y, %I:%M %p"))
    lines.append("Pending: " + str(len(items)))

    if not items:
        lines += ["", "Nothing is pending."]
    else:
        lines += ["", "By subject:"]
        groups = {}
        for item in items:
            code = (item.get("subject") or {}).get("code", "?")
            groups.setdefault(code, []).append(item)

        def first_due(group):
            dates = [due_date(i.get("dueDate")) for i in group]
            dates = [d for d in dates if d]
            return min(dates) if dates else today.replace(year=2999)

        for code in sorted(groups, key=lambda c: first_due(groups[c])):
            group = groups[code]
            name = (group[0].get("subject") or {}).get("name", "")
            lines += ["", "%s - %s (%d)" % (code, name, len(group))]
            group.sort(key=lambda i: (due_date(i.get("dueDate")) or today.replace(year=2999)))
            for item in group:
                due = due_date(item.get("dueDate"))
                if due is None:
                    due_text = "no due date"
                elif due == today:
                    due_text = "due TODAY"
                elif due == today + timedelta(days=1):
                    due_text = "due TOMORROW"
                else:
                    due_text = "due " + due.strftime("%d %b")
                method = str(item.get("method") or "").replace("_", " ").lower()
                lines.append("  - %s [%s] - %s" % (item.get("title"), method, due_text))

        due_today = [i for i in items if due_date(i.get("dueDate")) == today]
        if due_today:
            lines += ["", "Due today: " + str(len(due_today))]
            for item in due_today:
                code = (item.get("subject") or {}).get("code", "?")
                lines.append("  - %s %s" % (code, item.get("title")))

    lines += ["", "Source: sidus.net, Assessments module."]
    return "\n".join(lines)


def send_telegram(token, chat_id, text):
    url = "https://api.telegram.org/bot%s/sendMessage" % token
    # Telegram allows 4096 characters in one message.
    chunks = []
    while text:
        chunks.append(text[:4000])
        text = text[4000:]
    web = opener()
    for chunk in chunks:
        post_json(web, url, {"chat_id": chat_id, "text": chunk,
                             "disable_web_page_preview": True})


def main():
    email = setting("SIDUS_EMAIL", "credentials.json", "email")
    password = setting("SIDUS_PASSWORD", "credentials.json", "password")
    token = setting("TELEGRAM_BOT_TOKEN", "telegram.json", "bot_token")
    chat_id = setting("TELEGRAM_CHAT_ID", "telegram.json", "chat_id")

    missing = [n for n, v in [("SIDUS_EMAIL", email), ("SIDUS_PASSWORD", password),
                              ("TELEGRAM_BOT_TOKEN", token), ("TELEGRAM_CHAT_ID", chat_id)]
               if not v]
    if missing:
        print("Missing settings: " + ", ".join(missing))
        return 1

    web = opener()
    try:
        post_json(web, API + "/auth/login", {"email": email, "password": password})
    except Exception as error:
        print("Sign-in failed: %s" % error)
        return 1

    try:
        data = get_json(web, API + "/v1/student-portal/me/assessments").get("data", [])
    except Exception as error:
        print("Could not read the assessments: %s" % error)
        return 1

    items = [i for i in data if i.get("computedStatus") == "ACTIVE"]
    report = build_report(items)
    print(report)

    try:
        send_telegram(token, chat_id, report)
        print("\nTelegram message sent.")
    except Exception as error:
        print("\nTelegram send failed: %s" % error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
