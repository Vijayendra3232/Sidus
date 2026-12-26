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
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone

API = "https://server.sidus.net/api"
HERE = os.path.dirname(os.path.abspath(__file__))
IST = timezone(timedelta(hours=5, minutes=30))

# The report goes out at 8:00 pm, 9:00 pm and 10:00 pm India time, and only on
# days that have a submission due today (or already late). GitHub can start a
# scheduled run hours late, so the job starts early, waits for the next
# reminder time, and sends each reminder once.
REMINDER_HOURS = (20, 21, 22)
MAX_WAIT_SECONDS = 5 * 3600 + 45 * 60
STATE_NAME = "last-sent.txt"


def setting(env_name, file_name, key):
    value = os.environ.get(env_name, "").strip()
    if value:
        return value
    path = os.path.join(HERE, file_name)
    if os.path.exists(path):
        with open(path, encoding="utf-8-sig") as handle:
            return (json.load(handle) or {}).get(key, "")
    return ""


def read_last_sent():
    path = os.path.join(HERE, STATE_NAME)
    if os.path.exists(path):
        with open(path, encoding="utf-8") as handle:
            return handle.read().strip()
    return ""


def write_last_sent(day):
    path = os.path.join(HERE, STATE_NAME)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(day + "\n")


def slot_key(stamp):
    return stamp.strftime("%Y-%m-%d %H:%M")


def decide(now, last_slot, force=False):
    """What this run must do: skip, wait (with seconds), or send.

    Also returns the reminder time this run belongs to."""
    if force:
        return ("send", 0, now)
    slots = [now.replace(hour=h, minute=0, second=0, microsecond=0) for h in REMINDER_HOURS]
    passed = [s for s in slots if s <= now]
    if passed:
        current = passed[-1]
        if last_slot == slot_key(current):
            return ("skip", 0, current)
        return ("send", 0, current)
    wait = (slots[0] - now).total_seconds()
    if wait > MAX_WAIT_SECONDS:
        return ("skip", 0, slots[0])
    return ("wait", wait, slots[0])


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


def split_items(items, today=None):
    """Return (items due today or late, items due later or with no date)."""
    if today is None:
        today = datetime.now(IST).date()
    today_items = [i for i in items if due_date(i.get("dueDate")) is not None
                   and due_date(i.get("dueDate")) <= today]
    later = [i for i in items if i not in today_items]
    return today_items, later


def build_report(items):
    now = datetime.now(IST)
    today = now.date()

    def due_of(item):
        return due_date(item.get("dueDate"))

    def subject_of(item):
        return (item.get("subject") or {}).get("code", "?")

    def line(item):
        method = str(item.get("method") or "").replace("_", " ").lower()
        text = "- %s %s [%s]" % (subject_of(item), item.get("title"), method)
        due = due_of(item)
        if due is not None and due < today:
            text += " (OVERDUE)"
        return text

    lines = [
        "🚨 Important submissions",
        "",
        "Time: " + now.strftime("%a, %d %b %Y, %I:%M %p"),
        "Pending: %d" % len(items),
    ]

    # Today's list also shows anything that is already late.
    today_items, later = split_items(items, today)
    today_items.sort(key=lambda i: (subject_of(i), str(i.get("title"))))

    later.sort(key=lambda i: (due_of(i) or date.max, subject_of(i), str(i.get("title"))))

    lines += ["", "🚨 Today submission (%d)" % len(today_items)]
    if today_items:
        lines += [line(i) for i in today_items]
    else:
        lines.append("- Nothing due today")

    lines += ["", "📅 Tomorrow and later days (%d)" % len(later)]
    if not later:
        lines.append("- Nothing else pending")
    else:
        groups = {}
        for item in later:
            groups.setdefault(due_of(item), []).append(item)
        for due in sorted(groups, key=lambda d: (d is None, d or date.max)):
            label = "No due date" if due is None else due.strftime("%a, %d %b")
            lines += ["", "%s (%d)" % (label, len(groups[due]))]
            lines += [line(i) for i in groups[due]]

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
    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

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

    force = os.environ.get("FORCE_SEND", "").strip().lower() in ("1", "true", "yes")
    action, wait, slot = decide(datetime.now(IST), read_last_sent(), force)
    if action == "skip":
        print("Nothing to do now: this reminder is already sent, or it is too early to wait.")
        return 0
    if action == "wait":
        print("Waiting %.1f minutes for %s IST..." % (wait / 60, slot.strftime("%I:%M %p")))
        sys.stdout.flush()
        time.sleep(wait)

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
    today_items, _ = split_items(items)
    if not today_items and not force:
        print("No submission due today. No message sent.")
        return 0
    report = build_report(items)
    print(report)

    try:
        send_telegram(token, chat_id, report)
        write_last_sent(slot_key(slot))
        print("\nTelegram message sent.")
    except Exception as error:
        print("\nTelegram send failed: %s" % error)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
