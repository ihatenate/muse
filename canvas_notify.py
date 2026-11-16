#!/usr/bin/env python3
"""Check Canvas for new grades, assignments and announcements and send
notifications to Discord and/or Telegram.

Only the Python standard library is used. Secrets come from environment
variables (see .env.example), never from this file.

Run once:            python3 canvas_notify.py
Run on a schedule:   add a cron entry, e.g. every 15 minutes:
                     */15 * * * * cd /path/to/muse && python3 canvas_notify.py
"""

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

STATE_FILE = Path(os.environ.get("STATE_FILE", Path(__file__).parent / "state.json"))
TIMEOUT = 20


# ---------- config ----------

def load_config():
    base = os.environ.get("CANVAS_BASE_URL", "").rstrip("/")
    token = os.environ.get("CANVAS_TOKEN", "")
    if not base or not token:
        sys.exit("Set CANVAS_BASE_URL and CANVAS_TOKEN (see .env.example).")
    return {
        "base": base,
        "token": token,
        "discord_webhook": os.environ.get("DISCORD_WEBHOOK_URL", ""),
        "telegram_token": os.environ.get("TELEGRAM_BOT_TOKEN", ""),
        "telegram_chat": os.environ.get("TELEGRAM_CHAT_ID", ""),
    }


# ---------- Canvas API ----------

def canvas_get(cfg, path, params=None):
    """GET a Canvas endpoint and follow pagination. Returns a list (or dict for single objects)."""
    url = f"{cfg['base']}/api/v1{path}"
    if params:
        url += "?" + urllib.parse.urlencode(params, doseq=True)
    results = []
    while url:
        req = urllib.request.Request(url, headers={"Authorization": f"Bearer {cfg['token']}"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.load(resp)
            link = resp.headers.get("Link", "")
        if not isinstance(data, list):
            return data
        results.extend(data)
        url = None
        for part in link.split(","):
            m = re.match(r'\s*<([^>]+)>;\s*rel="next"', part)
            if m:
                url = m.group(1)
    return results


def fetch_courses(cfg):
    return canvas_get(cfg, "/courses", {"enrollment_state": "active", "per_page": 100})


def fetch_grades(cfg, course_id):
    """Current course score for the signed-in student."""
    enrollments = canvas_get(cfg, f"/courses/{course_id}/enrollments",
                             {"user_id": "self", "type[]": "StudentEnrollment"})
    for e in enrollments:
        grades = e.get("grades") or {}
        return {"current_score": grades.get("current_score"),
                "current_grade": grades.get("current_grade")}
    return {}


def fetch_submissions(cfg, course_id):
    return canvas_get(cfg, f"/courses/{course_id}/students/submissions",
                      {"student_ids[]": "self", "per_page": 100})


def fetch_assignments(cfg, course_id):
    return canvas_get(cfg, f"/courses/{course_id}/assignments", {"per_page": 100})


def fetch_announcements(cfg, course_ids):
    """Announcements from the last 30 days across the given courses."""
    start_date = (datetime.now(timezone.utc) - timedelta(days=30)).date().isoformat()
    params = {"context_codes[]": [f"course_{cid}" for cid in course_ids],
              "start_date": start_date, "per_page": 100}
    return canvas_get(cfg, "/announcements", params)


# ---------- state ----------

def load_state():
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    return {"first_run": True, "grades": {}, "graded": {}, "assignments": [], "announcements": []}


def save_state(state):
    tmp = STATE_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(STATE_FILE)


# ---------- sending ----------

def send_discord(cfg, text):
    if not cfg["discord_webhook"]:
        return
    body = json.dumps({"content": text[:1900]}).encode()
    req = urllib.request.Request(cfg["discord_webhook"], data=body,
                                 headers={"Content-Type": "application/json",
                                          "User-Agent": "canvas-notify/1.0"})
    urllib.request.urlopen(req, timeout=TIMEOUT).close()


def send_telegram(cfg, text):
    if not (cfg["telegram_token"] and cfg["telegram_chat"]):
        return
    url = f"https://api.telegram.org/bot{cfg['telegram_token']}/sendMessage"
    body = urllib.parse.urlencode({"chat_id": cfg["telegram_chat"],
                                   "text": text[:4000],
                                   "disable_web_page_preview": "true"}).encode()
    urllib.request.urlopen(url, data=body, timeout=TIMEOUT).close()


def notify(cfg, text):
    print(text)
    for sender in (send_discord, send_telegram):
        try:
            sender(cfg, text)
        except (urllib.error.URLError, OSError) as exc:
            print(f"  ! failed to send via {sender.__name__}: {exc}", file=sys.stderr)


# ---------- main logic ----------

def main():
    cfg = load_config()
    state = load_state()
    first_run = state.get("first_run", False)
    messages = []

    courses = fetch_courses(cfg)
    course_names = {c["id"]: c.get("name", f"Course {c['id']}") for c in courses}

    for cid, cname in course_names.items():
        # Grades: report when the overall course score changes.
        grades = fetch_grades(cfg, cid)
        key = str(cid)
        old = state["grades"].get(key)
        if grades and old is not None and grades != old and not first_run:
            messages.append(
                f"📊 {cname}: course grade is now "
                f"{grades.get('current_score')}% ({grades.get('current_grade') or 'no letter'})"
                f" (was {old.get('current_score')}%)")
        state["grades"][key] = grades

        # Graded assignments: report each new grade or changed score.
        seen = state["graded"]
        for sub in fetch_submissions(cfg, cid):
            if sub.get("score") is None:
                continue
            sid = str(sub["assignment_id"])
            marker = f"{sub['score']}|{sub.get('graded_at')}"
            if seen.get(sid) != marker:
                if seen.get(sid) is not None and not first_run:
                    messages.append(f"📝 {cname}: graded assignment {sub['assignment_id']} "
                                    f"— score {sub['score']}")
                seen[sid] = marker

    # New assignments and announcements.
    seen_assignments = set(state["assignments"])
    for cid, cname in course_names.items():
        for a in fetch_assignments(cfg, cid):
            aid = str(a["id"])
            if aid not in seen_assignments:
                seen_assignments.add(aid)
                if not first_run:
                    due = a.get("due_at") or "no due date"
                    messages.append(f"🆕 {cname}: new assignment \"{a.get('name')}\" — due {due}")
    state["assignments"] = sorted(seen_assignments)

    seen_ann = set(state["announcements"])
    for ann in fetch_announcements(cfg, list(course_names)):
        aid = str(ann["id"])
        if aid not in seen_ann:
            seen_ann.add(aid)
            if not first_run:
                cname = ann.get("context_code", "").replace("course_", "")
                cname = course_names.get(int(cname), "Class") if cname.isdigit() else "Class"
                messages.append(f"📢 {cname}: \"{ann.get('title')}\"\n{ann.get('html_url', '')}")
    state["announcements"] = sorted(seen_ann)

    if first_run:
        print("First run: recorded current Canvas state. No notifications sent this time.")
    for msg in messages:
        notify(cfg, msg)
    if not messages and not first_run:
        print("No new updates.")

    state["first_run"] = False
    state["last_checked"] = datetime.now(timezone.utc).isoformat()
    save_state(state)


if __name__ == "__main__":
    main()
