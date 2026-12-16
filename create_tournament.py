import os
import json
import smtplib
from email.mime.text import MIMEText
import requests
from datetime import datetime, timedelta

TOKEN = os.getenv("LICHESS_TOKEN", "").strip()
if not TOKEN:
    raise Exception("LICHESS_TOKEN is missing.")

GMAIL_ADDRESS = os.getenv("GMAIL_ADDRESS", "").strip()
GMAIL_APP_PASSWORD = os.getenv("GMAIL_APP_PASSWORD", "").strip()
NOTIFY_EMAIL = os.getenv("NOTIFY_EMAIL", "").strip() or GMAIL_ADDRESS

MODE = os.getenv("MODE", "weekly").strip().lower()
INSTANT_LEAD_MINUTES = 5

TEAM_ID = "kidschessclub"
TEAM_NAME = "KidsChessClub"
COUNTER_FILE = "counter.txt"
COUNTER_START = 82
LAST_TOURNAMENT_FILE = "last_tournament.json"
# Every weekly tournament, so results still find one after a newer one exists.
TOURNAMENTS_FILE = "tournaments.json"
# Scheduled runs only create a tournament this close to its start. A delayed run
# that lands after Wednesday's start must not create next week's.
CREATE_WINDOW = timedelta(hours=48)
MANUAL_RUN = os.getenv("GITHUB_EVENT_NAME", "") == "workflow_dispatch"
PUZZLE_PAGE_URL = "https://kkirankumarbec.github.io/lichess-weekly-auto/"

CLOCK_MINUTES = 5
CLOCK_INCREMENT = 0
DURATION_MINUTES = 30
RATED = True

IST_OFFSET = timedelta(hours=5, minutes=30)


def next_wednesday():
    now = datetime.utcnow()
    days = (2 - now.weekday()) % 7
    dt = (now + timedelta(days=days)).replace(
        hour=14, minute=45, second=0, microsecond=0
    )
    if dt <= now:
        dt += timedelta(days=7)
    return dt


def load_counter():
    try:
        with open(COUNTER_FILE) as f:
            return int(f.read().strip())
    except (FileNotFoundError, ValueError):
        return COUNTER_START


def save_counter(n):
    with open(COUNTER_FILE, "w") as f:
        f.write(str(n))


def load_json(path, default):
    try:
        with open(path) as f:
            return json.load(f)
    except (FileNotFoundError, ValueError):
        return default


def save_json(path, data):
    with open(path, "w") as f:
        json.dump(data, f, indent=2)


def record_tournament(entry):
    tournaments = load_json(TOURNAMENTS_FILE, [])
    if all(t["id"] != entry["id"] for t in tournaments):
        tournaments.append(entry)
        save_json(TOURNAMENTS_FILE, tournaments)


def send_match_day_email(last, now):
    """Email the link on the day itself, once, if it was created earlier."""
    if (now + IST_OFFSET).strftime("%Y-%m-%d") != last["ist_date"]:
        print(f"Tournament {last['code']} for {last['ist_date']} already "
              f"exists - nothing to do until match day.")
        return
    if last.get("match_day_emailed"):
        print(f"Match-day email for {last['code']} already sent.")
        return
    ist_start = datetime.strptime(last["ist_start"], "%Y-%m-%d %H:%M")
    url = f"https://lichess.org/tournament/{last['id']}"
    subject, body = build_email(last["code"], url, ist_start, "weekly")
    send_email("TODAY: " + subject, body)
    last["match_day_emailed"] = True
    save_json(LAST_TOURNAMENT_FILE, last)


def send_email(subject, body):
    if not (GMAIL_ADDRESS and GMAIL_APP_PASSWORD and NOTIFY_EMAIL):
        print("Email not configured (GMAIL_ADDRESS / GMAIL_APP_PASSWORD / "
              "NOTIFY_EMAIL missing) - skipping email:", subject)
        return
    msg = MIMEText(body)
    msg["Subject"] = subject
    msg["From"] = GMAIL_ADDRESS
    msg["To"] = NOTIFY_EMAIL
    with smtplib.SMTP_SSL("smtp.gmail.com", 465) as server:
        server.login(GMAIL_ADDRESS, GMAIL_APP_PASSWORD)
        server.sendmail(GMAIL_ADDRESS, [NOTIFY_EMAIL], msg.as_string())
    print("Notification email sent to", NOTIFY_EMAIL)


def fmt_time(ist_dt):
    return ist_dt.strftime('%I:%M %p').lstrip('0')


def tournament_description(code, ist_start):
    return (
        f"{code} | {ist_start.strftime('%A, %d %B %Y')} | "
        f"{fmt_time(ist_start)} IST | "
        f"{CLOCK_MINUTES}+{CLOCK_INCREMENT} blitz, "
        f"{DURATION_MINUTES}-min arena, "
        f"{'rated' if RATED else 'casual'}.\n\n"
        f"{TEAM_NAME} team members only - join code shared in the group.\n\n"
        f"DO: log in as yourself, play every game, think for yourself, "
        f"finish your games, be a good sport.\n\n"
        f"DON'T: share the link/code outside the group, get outside help, "
        f"let others play your moves, stall, or use multiple accounts."
    )


def build_email(code, url, ist_start, mode):
    date_str = ist_start.strftime('%d %b %Y')
    short_date = ist_start.strftime('%a %d %b')
    time_str = fmt_time(ist_start)
    subject = f"KidsChessClub Tournament {code} - {short_date}, {time_str} IST"
    body = f"""{code} | {date_str} | {time_str} IST (join a few minutes early)
{CLOCK_MINUTES}+{CLOCK_INCREMENT} Blitz, {DURATION_MINUTES}-min arena, \
{'rated' if RATED else 'casual'} | {TEAM_NAME} team members only
Join code: {code}

Tournament link (tap to open):
{url}

Share the link and code in the WhatsApp group.
"""
    if mode == "weekly":
        body += f"""
Puzzle homework (same link every week, bookmark it):
{PUZZLE_PAGE_URL}
"""
    return subject, body


def send_alert(message):
    try:
        send_email(f"[ALERT] lichess-weekly-auto ({MODE}) did not run", message)
    except Exception as exc:
        print("Also failed to send the alert email:", exc)


def main():
    now = datetime.utcnow()

    if MODE == "instant":
        start = now + timedelta(minutes=INSTANT_LEAD_MINUTES)
        ist_day = (now + IST_OFFSET).day
        code = f"KCC{ist_day}"
        counter_n = None
    else:
        start = next_wednesday()
        target_ist_date = (start + IST_OFFSET).strftime("%Y-%m-%d")
        last = load_json(LAST_TOURNAMENT_FILE, {})
        if last.get("ist_date") == target_ist_date:
            send_match_day_email(last, now)
            return
        if start - now > CREATE_WINDOW and not MANUAL_RUN:
            print(f"Next tournament is {target_ist_date} - too early to create "
                  f"it, nothing to do.")
            return
        counter_n = load_counter()
        code = f"KCC{counter_n}"

    if start <= now + timedelta(minutes=1):
        raise SystemExit(
            f"Computed start {start} UTC is in the past or too soon. Aborting "
            f"so a broken tournament is not created."
        )

    start_ms = int(start.timestamp() * 1000)
    ist_start = start + IST_OFFSET

    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "Accept": "application/json",
    }

    payload = {
        "name": code,
        "clockTime": CLOCK_MINUTES,
        "clockIncrement": CLOCK_INCREMENT,
        "minutes": DURATION_MINUTES,
        "rated": "true" if RATED else "false",
        "berserkable": "false",
        "streakable": "false",
        "variant": "standard",
        "chatFor": 0,
        "startDate": start_ms,
        "description": tournament_description(code, ist_start),
        "conditions.teamMember.teamId": TEAM_ID,
        "password": code,
    }

    print("=" * 60)
    print("Creating tournament")
    print("Mode       :", MODE)
    print("Code       :", code)
    print("Starts UTC :", start)
    print("Starts IST :", ist_start.strftime("%a %d %b %Y, %I:%M %p"))
    print("=" * 60)

    response = requests.post(
        "https://lichess.org/api/tournament",
        headers=headers,
        data=payload,
    )

    if not response.ok:
        print("Lichess API error:", response.status_code)
        print(response.text)
    response.raise_for_status()

    data = response.json()
    url = f"https://lichess.org/tournament/{data['id']}" if "id" in data else None

    if counter_n is not None:
        save_counter(counter_n + 1)
        print("Counter advanced to", counter_n + 1)

    print("=" * 60)
    if url:
        print("Tournament URL")
        print(url)
    print("=" * 60)
    print("Tournament Created Successfully")

    if MODE == "weekly" and url:
        entry = {
            "id": data["id"],
            "code": code,
            "ist_date": ist_start.strftime("%Y-%m-%d"),
            "ist_start": ist_start.strftime("%Y-%m-%d %H:%M"),
        }
        record_tournament(entry)
        save_json(LAST_TOURNAMENT_FILE, entry)
        print("Recorded", LAST_TOURNAMENT_FILE)

    if url:
        subject, body = build_email(code, url, ist_start, MODE)
        send_email(subject, body)
        if MODE == "weekly" and (now + IST_OFFSET).date() == ist_start.date():
            entry["match_day_emailed"] = True
            save_json(LAST_TOURNAMENT_FILE, entry)


if __name__ == "__main__":
    try:
        main()
    except SystemExit as exc:
        send_alert(str(exc))
        raise
    except Exception as exc:
        send_alert(f"{type(exc).__name__}: {exc}")
        raise
