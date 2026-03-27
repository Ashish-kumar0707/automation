import os
import sys
import json
import time
import requests
from dotenv import load_dotenv
import logging

load_dotenv()

TELEGRAM_TOKEN = os.getenv("TELEGRAM_TOKEN")
TELEGRAM_CHAT_ID = os.getenv("TELEGRAM_CHAT_ID")
DARWINBOX_COOKIES = os.getenv("DARWINBOX_COOKIES")

POLL_INTERVAL = 60
STATUS_FILE = "status.json"

PEOPLE = [
    {"name": "Person 1", "user_id": "1581746"},
    {"name": "Person 2", "user_id": "1579653"},
]

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s  %(levelname)-8s  %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger(__name__)


def parse_cookies(cookie_str: str) -> dict:
    cookies = {}
    for part in cookie_str.split(";"):
        part = part.strip()
        if "=" in part:
            k, v = part.split("=", 1)
            cookies[k.strip()] = v.strip()
    return cookies


def get_attendance_status(cookies: dict, user_id: str) -> dict:
    pbq_token = cookies.get("pbqBeYWPUn", "")
    session = requests.Session()
    session.cookies.update(cookies)
    resp = session.post(
        "https://capillarytech.darwinbox.in/attendance/attendance/GetAttendanceEmployeeStatus",
        headers={
            "accept": "application/json, text/plain, */*",
            "content-type": "application/json",
            "origin": "https://capillarytech.darwinbox.in",
            "referer": f"https://capillarytech.darwinbox.in/ms/db/profile/view/{user_id}",
            "x-requested-with": "XMLHttpRequest",
        },
        json={
            "user_id": user_id,
            "from_profile_api": True,
            "pbqBeYWPUn": pbq_token,
            "_rolesData": [],
        },
        timeout=15,
        allow_redirects=False,
    )
    if resp.status_code in (301, 302, 303, 307, 308):
        raise requests.HTTPError(response=resp)
    resp.raise_for_status()
    return resp.json()


def send_telegram(message: str):
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage",
            json={"chat_id": TELEGRAM_CHAT_ID, "text": message},
            timeout=10,
        )
        log.info(f"Telegram sent (HTTP {r.status_code})")
    except Exception as exc:
        log.error(f"Telegram failed: {exc}")


def load_last_statuses() -> dict:
    if os.path.exists(STATUS_FILE):
        with open(STATUS_FILE) as f:
            return json.load(f)
    return {}


def save_last_statuses(statuses: dict):
    with open(STATUS_FILE, "w") as f:
        json.dump(statuses, f, indent=2)


def check_all(cookies: dict, last_statuses: dict) -> dict:
    for person in PEOPLE:
        name = person["name"]
        user_id = person["user_id"]
        try:
            data = get_attendance_status(cookies, user_id)
            status_code = data.get("data", {}).get("employee_status_code", "")
            status_label = data.get("data", {}).get("employee_status", "unknown")

            log.info(f"[{name}] {status_label!r} ({status_code})")

            prev = last_statuses.get(user_id)
            if prev is not None and prev != status_code:
                send_telegram(
                    f"🔔 {name} status changed:\n{prev} → {status_code} ({status_label})"
                )

            last_statuses[user_id] = status_code

        except requests.HTTPError as exc:
            code = exc.response.status_code if exc.response is not None else 0
            if code in (301, 302, 303, 307, 308, 401, 403):
                log.error(f"[{name}] Session expired (HTTP {code}) — update DARWINBOX_COOKIES.")
                send_telegram(f"⚠️ [{name}] Session expired. Update DARWINBOX_COOKIES secret.")
            else:
                log.error(f"[{name}] HTTP error {code}: {exc}")
        except Exception as exc:
            log.error(f"[{name}] Error: {exc}")

    return last_statuses


def run_once():
    """Single check — used by GitHub Actions."""
    if not DARWINBOX_COOKIES:
        log.error("DARWINBOX_COOKIES not set — exiting.")
        sys.exit(1)
    cookies = parse_cookies(DARWINBOX_COOKIES)
    last_statuses = load_last_statuses()
    updated = check_all(cookies, last_statuses)
    save_last_statuses(updated)


def run_continuous():
    """Polling loop — used for local / Fly.io."""
    if not DARWINBOX_COOKIES:
        log.error("DARWINBOX_COOKIES not set — exiting.")
        sys.exit(1)
    cookies = parse_cookies(DARWINBOX_COOKIES)
    last_statuses = {p["user_id"]: None for p in PEOPLE}
    log.info(f"Starting monitor for {len(PEOPLE)} people — polling every {POLL_INTERVAL}s")
    while True:
        last_statuses = check_all(cookies, last_statuses)
        time.sleep(POLL_INTERVAL)


if __name__ == "__main__":
    if "--once" in sys.argv:
        run_once()
    else:
        run_continuous()
