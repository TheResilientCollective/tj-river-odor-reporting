"""
SMS conversation state machine for odor reporting.

States
------
new               → first message ever received
awaiting_consent  → sent opt-in prompt, waiting YES/NO
awaiting_location → need location (GPS link sent + cross-street fallback offered)
awaiting_strength → have user+location; asking 1–5 strength
awaiting_setting  → asking inside / outside-street / outside-valley
awaiting_time     → asking if NOW or approximate time
awaiting_group    → optional: asking number of people (reply SKIP to skip)
idle              → observation complete; ready for next report
opted_out         → user declined or STOPped
"""

import json
import logging
import re
import uuid
from datetime import datetime, timezone, timedelta

import pytz

from config import GPS_BASE_URL, OPT_OUT_KEYWORDS, OPT_IN_KEYWORDS, LOCAL_TZ
import db
import location as loc
from pinpoint_client import send_sms

logger = logging.getLogger(__name__)


# ── Period helpers ─────────────────────────────────────────────────────────────

def _get_period_date(dt: datetime) -> str:
    """Return YYYY-MM-DD of the noon (local time) that started the current period."""
    tz = pytz.timezone(LOCAL_TZ)
    local = dt.astimezone(tz)
    if local.hour >= 12:
        return local.strftime("%Y-%m-%d")
    return (local - timedelta(days=1)).strftime("%Y-%m-%d")


def _parse_time(text: str, now: datetime) -> str:
    """
    Try to parse a user-supplied time like '2am', '3:30am', '11:15 PM'.
    Returns ISO timestamp string. Falls back to now.
    """
    text = text.strip().lower()
    if text in ("now", "just now", "right now"):
        return now.isoformat()

    tz = pytz.timezone(LOCAL_TZ)
    local_now = now.astimezone(tz)

    # e.g. "2am", "3:30am", "11:15 pm"
    m = re.match(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", text)
    if not m:
        return now.isoformat()

    hour = int(m.group(1))
    minute = int(m.group(2) or 0)
    period = m.group(3)

    if period == "pm" and hour != 12:
        hour += 12
    elif period == "am" and hour == 12:
        hour = 0

    # Guess the date: if the parsed time is in the future, assume yesterday
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate > local_now:
        candidate -= timedelta(days=1)

    return candidate.isoformat()


# ── Message templates ──────────────────────────────────────────────────────────

MSG_CONSENT = (
    "Hi! TJ River Resilient Collective is collecting community odor reports for "
    "Imperial Beach. Your reports help track H2S events. Reply YES to participate "
    "or STOP to opt out. Msg&data rates may apply."
)
MSG_OPTED_OUT = "You're unsubscribed. Text JOIN to rejoin."
MSG_REJOIN = "Welcome back! "  # followed by location check
MSG_LOCATION_REQUEST = (
    "To include your location, tap this link (works in 15 min): {gps_url}\n"
    "Or just text your nearest cross-street, e.g. 'Palm & 13th'."
)
MSG_STRENGTH = (
    "Thanks! How strong is the odor right now?\n"
    "1=Barely noticeable  2=Mild  3=Moderate  4=Strong  5=Overwhelming"
)
MSG_SETTING = (
    "Where are you?\n"
    "1) Inside\n"
    "2) Outside near a street\n"
    "3) Outside in the valley/open area"
)
MSG_TIME = "Is this happening NOW? If not, what time approximately? (e.g. '2am', '11:30pm')"
MSG_GROUP = "How many people are with you? (Reply SKIP to skip)"
MSG_THANKS = (
    "Report recorded — thank you! Your data helps the community. "
    "Reply again if the odor changes."
)
MSG_REPEAT = "Got it — another report for tonight. "  # followed by strength question
MSG_INVALID = "Sorry, I didn't understand that. "
MSG_LOCATION_STORED = "Got your location. "


# ── Main entry point ───────────────────────────────────────────────────────────

def handle_incoming(phone: str, body: str) -> None:
    """Process one incoming SMS and advance the conversation."""
    body = body.strip()
    word = body.split()[0].lower() if body else ""
    now = datetime.now(timezone.utc)

    # Global opt-out (carriers enforce this but we mirror it)
    if word in OPT_OUT_KEYWORDS:
        db.update_user(phone, {"opted_out": True, "consent_date": None})
        db.clear_session(phone)
        send_sms(phone, MSG_OPTED_OUT)
        return

    user = db.get_user(phone)
    session = db.get_session(phone)
    state = session["state"] if session else ("opted_out" if (user and user.get("opted_out")) else "new")
    context = json.loads(session["context"]) if session else {}

    if not user:
        user = db.create_user(phone)

    if state == "opted_out":
        if word in OPT_IN_KEYWORDS:
            db.update_user(phone, {"opted_out": False})
            state = "new" if not user.get("consent_date") else "idle"
        else:
            send_sms(phone, MSG_OPTED_OUT)
            return

    if state == "new":
        _send_consent(phone)
        return

    if state == "awaiting_consent":
        _handle_consent(phone, word, user, now)
        return

    if state == "awaiting_location":
        _handle_location(phone, body, user, context, now)
        return

    if state in ("idle", None):
        # Returning user — start a new observation
        _start_observation(phone, user, context, now)
        return

    if state == "awaiting_strength":
        _handle_strength(phone, word, context, now)
        return

    if state == "awaiting_setting":
        _handle_setting(phone, word, context, now)
        return

    if state == "awaiting_time":
        _handle_time(phone, body, context, now)
        return

    if state == "awaiting_group":
        _handle_group(phone, word, context, now)
        return

    # Fallback
    send_sms(phone, MSG_INVALID + "Please wait for the next prompt.")


# ── State handlers ─────────────────────────────────────────────────────────────

def _send_consent(phone: str) -> None:
    db.save_session(phone, "awaiting_consent", {})
    send_sms(phone, MSG_CONSENT)


def _handle_consent(phone: str, word: str, user: dict, now: datetime) -> None:
    if word in OPT_IN_KEYWORDS | {"y"}:
        db.update_user(phone, {"consent_date": now.isoformat()})
        _check_location_then_continue(phone, user, {}, now)
    else:
        db.update_user(phone, {"opted_out": True})
        db.clear_session(phone)
        send_sms(phone, MSG_OPTED_OUT)


def _check_location_then_continue(phone: str, user: dict, context: dict, now: datetime) -> None:
    if user.get("raw_lat"):
        # We already have a location — go straight to odor questions
        context.setdefault("session_id", str(uuid.uuid4()))
        _start_observation(phone, user, context, now)
    else:
        token = db.create_gps_token(phone)
        gps_url = f"{GPS_BASE_URL}/gps?t={token}"
        db.save_session(phone, "awaiting_location", context)
        send_sms(phone, MSG_LOCATION_REQUEST.format(gps_url=gps_url))


def _handle_location(phone: str, body: str, user: dict, context: dict, now: datetime) -> None:
    # If the user provided a GPS fix via the web page, this state would already
    # be resolved by handle_gps_submission(); arriving here means they texted
    # a cross-street instead.
    coords = loc.geocode_cross_street(body)
    if not coords:
        token = db.create_gps_token(phone)
        gps_url = f"{GPS_BASE_URL}/gps?t={token}"
        send_sms(
            phone,
            f"Couldn't find that cross-street. Try again (e.g., 'Palm & 13th') "
            f"or tap: {gps_url}",
        )
        return

    raw_lat, raw_lon = coords
    # Determine zone for fuzzing — assume street for cross-street input
    zone = "valley" if loc.is_in_river_valley(raw_lat, raw_lon) else "street"
    fuzzy_lat, fuzzy_lon, method = loc.fuzz_location(raw_lat, raw_lon, "outdoor_street")
    db.update_user_location(
        phone, "cross_street", body, raw_lat, raw_lon, fuzzy_lat, fuzzy_lon, zone
    )
    user = db.get_user(phone)  # reload with new location
    send_sms(phone, MSG_LOCATION_STORED)
    _start_observation(phone, user, context, now)


def _start_observation(phone: str, user: dict, context: dict, now: datetime) -> None:
    period = _get_period_date(now)
    is_repeat = db.has_observation_this_period(phone, period)
    context = {
        "session_id": str(uuid.uuid4()),
        "period_date": period,
        "reported_at": now.isoformat(),
        "is_repeat": is_repeat,
    }
    db.save_session(phone, "awaiting_strength", context)
    prefix = MSG_REPEAT if is_repeat else ""
    send_sms(phone, prefix + MSG_STRENGTH)


def _handle_strength(phone: str, word: str, context: dict, now: datetime) -> None:
    if word not in {"1", "2", "3", "4", "5"}:
        send_sms(phone, MSG_INVALID + MSG_STRENGTH)
        return
    context["strength"] = int(word)
    db.save_session(phone, "awaiting_setting", context)
    send_sms(phone, MSG_SETTING)


def _handle_setting(phone: str, word: str, context: dict, now: datetime) -> None:
    mapping = {"1": "indoor", "2": "outdoor_street", "3": "outdoor_valley"}
    if word not in mapping:
        send_sms(phone, MSG_INVALID + MSG_SETTING)
        return
    context["indoor_outdoor"] = mapping[word]
    db.save_session(phone, "awaiting_time", context)
    send_sms(phone, MSG_TIME)


def _handle_time(phone: str, body: str, context: dict, now: datetime) -> None:
    context["observed_at"] = _parse_time(body, now)
    db.save_session(phone, "awaiting_group", context)
    send_sms(phone, MSG_GROUP)


def _handle_group(phone: str, word: str, context: dict, now: datetime) -> None:
    group_size = None
    if word not in ("skip", "s", "no", "none"):
        m = re.match(r"(\d+)", word)
        if m:
            group_size = int(m.group(1))
        else:
            send_sms(phone, MSG_INVALID + MSG_GROUP)
            return

    context["group_size"] = group_size
    _save_and_complete(phone, context, now)


def _save_and_complete(phone: str, context: dict, now: datetime) -> None:
    user = db.get_user(phone)
    raw_lat = float(user["raw_lat"]) if user.get("raw_lat") else None
    raw_lon = float(user["raw_lon"]) if user.get("raw_lon") else None
    indoor_outdoor = context["indoor_outdoor"]

    if raw_lat is not None:
        fuzzy_lat, fuzzy_lon, fuzzy_method = loc.fuzz_location(raw_lat, raw_lon, indoor_outdoor)
    else:
        fuzzy_lat = fuzzy_lon = fuzzy_method = None

    db.save_observation(
        phone=phone,
        period_date=context["period_date"],
        session_id=context["session_id"],
        observed_at=context["observed_at"],
        reported_at=context["reported_at"],
        strength=context["strength"],
        indoor_outdoor=indoor_outdoor,
        raw_lat=raw_lat,
        raw_lon=raw_lon,
        fuzzy_lat=fuzzy_lat,
        fuzzy_lon=fuzzy_lon,
        fuzzy_method=fuzzy_method,
        group_size=context.get("group_size"),
        is_repeat_period=context.get("is_repeat", False),
    )
    db.clear_session(phone)
    # Update idle state so next text starts a fresh observation
    db.save_session(phone, "idle", {})
    send_sms(phone, MSG_THANKS)


# ── GPS web callback ───────────────────────────────────────────────────────────

def handle_gps_submission(token: str, lat: float, lon: float) -> bool:
    """Called from API Gateway when the user submits GPS coordinates via browser."""
    phone = db.consume_gps_token(token)
    if not phone:
        return False

    user = db.get_user(phone)
    if not user or user.get("opted_out"):
        return False

    zone = "valley" if loc.is_in_river_valley(lat, lon) else "street"
    # Defer final fuzzing to observation time (we need indoor_outdoor first)
    fuzzy_lat, fuzzy_lon, method = loc.fuzz_location(lat, lon, "outdoor_street")
    db.update_user_location(phone, "gps", "GPS", lat, lon, fuzzy_lat, fuzzy_lon, zone)

    session = db.get_session(phone)
    context = json.loads(session["context"]) if session else {}
    user = db.get_user(phone)
    now = datetime.now(timezone.utc)

    send_sms(phone, MSG_LOCATION_STORED)
    _start_observation(phone, user, context, now)
    return True
