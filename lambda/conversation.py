"""
SMS conversation state machine for odor reporting.

States
------
new                → first message ever received
awaiting_language  → sent bilingual language-select prompt, waiting for 1/2
awaiting_consent   → sent opt-in prompt, waiting YES/SÍ/NO
awaiting_location  → need location (GPS link sent + cross-street fallback offered)
awaiting_strength  → have user+location; asking 1–5 strength
awaiting_setting   → asking inside / outside-street / outside-valley
awaiting_time      → asking if NOW/AHORA or approximate time
awaiting_group     → optional: asking number of people (reply SKIP/OMITIR to skip)
idle               → observation complete; ready for next report
opted_out          → user declined or STOPped

Language selection
------------------
On first contact, country code (+52 → es, +1 → ask) determines whether we skip
the language-select step. The chosen language is saved to the user record and
propagated through session context so every message is in the right language,
including the GPS web callback path.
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
import messages
from pinpoint_client import send_sms

logger = logging.getLogger(__name__)

# Spanish variants accepted wherever SKIP is expected
_SKIP_WORDS = {"skip", "s", "no", "none", "omitir", "saltar", "ninguno"}

# Spanish YES accepted at consent (carrier opt-in keywords stay English-only)
_YES_WORDS = OPT_IN_KEYWORDS | {"y", "sí", "si"}


# ── Language helpers ───────────────────────────────────────────────────────────

def _get_lang(user: dict | None) -> str:
    """Return saved language preference, defaulting to English."""
    return (user or {}).get("language") or "en"


def _detect_language_hint(phone: str) -> str | None:
    """Return a default language from the country code, or None if uncertain.

    +52 (Mexico) → Spanish with high confidence.
    +1 (US/Canada) → uncertain; caller should ask.
    """
    if phone.startswith("+52"):
        return "es"
    return None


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
    Parse a user-supplied time like '2am', '3:30am', '11:15 PM', 'ahora'.
    Returns ISO timestamp string. Falls back to now.
    """
    text = text.strip().lower()
    if text in ("now", "just now", "right now", "ahora", "ya", "ahorita"):
        return now.isoformat()

    tz = pytz.timezone(LOCAL_TZ)
    local_now = now.astimezone(tz)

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

    # If the parsed time is in the future, assume yesterday
    candidate = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if candidate > local_now:
        candidate -= timedelta(days=1)

    return candidate.isoformat()


# ── Main entry point ───────────────────────────────────────────────────────────

def handle_incoming(phone: str, body: str) -> None:
    """Process one incoming SMS and advance the conversation."""
    body = body.strip()
    word = body.split()[0].lower() if body else ""
    now = datetime.now(timezone.utc)

    # Global opt-out (carriers enforce STOP, but we mirror it for all keywords)
    if word in OPT_OUT_KEYWORDS:
        user = db.get_user(phone)
        lang = _get_lang(user)
        db.update_user(phone, {"opted_out": True, "consent_date": None})
        db.clear_session(phone)
        send_sms(phone, messages.get("opted_out", lang))
        return

    user = db.get_user(phone)
    session = db.get_session(phone)
    state = session["state"] if session else ("opted_out" if (user and user.get("opted_out")) else "new")
    context = json.loads(session["context"]) if session else {}

    # lang: session context wins (preserves choice mid-flow), then user profile, then default
    lang = context.get("lang") or _get_lang(user)

    if not user:
        user = db.create_user(phone)

    if state == "opted_out":
        if word in OPT_IN_KEYWORDS:
            db.update_user(phone, {"opted_out": False})
            state = "new" if not user.get("consent_date") else "idle"
        else:
            send_sms(phone, messages.get("opted_out", lang))
            return

    if state == "new":
        hint = _detect_language_hint(phone)
        if hint:
            db.update_user(phone, {"language": hint})
            lang = hint
            _send_consent(phone, lang)
        else:
            _send_language_select(phone)
        return

    if state == "awaiting_language":
        _handle_language_select(phone, word, now)
        return

    if state == "awaiting_consent":
        _handle_consent(phone, word, user, now, lang)
        return

    if state == "awaiting_location":
        _handle_location(phone, body, user, context, now, lang)
        return

    if state in ("idle", None):
        _start_observation(phone, user, context, now, lang)
        return

    if state == "awaiting_strength":
        _handle_strength(phone, word, context, now, lang)
        return

    if state == "awaiting_setting":
        _handle_setting(phone, word, context, now, lang)
        return

    if state == "awaiting_time":
        _handle_time(phone, body, context, now, lang)
        return

    if state == "awaiting_group":
        _handle_group(phone, word, context, now, lang)
        return

    send_sms(phone, messages.get("invalid", lang))


# ── State handlers ─────────────────────────────────────────────────────────────

def _send_language_select(phone: str) -> None:
    db.save_session(phone, "awaiting_language", {})
    send_sms(phone, messages.get("language_select"))


def _handle_language_select(phone: str, word: str, now: datetime) -> None:
    if word == "1":
        lang = "en"
    elif word == "2":
        lang = "es"
    else:
        # Re-send the bilingual prompt; don't assume a language yet
        send_sms(phone, messages.get("language_select"))
        return
    db.update_user(phone, {"language": lang})
    _send_consent(phone, lang)


def _send_consent(phone: str, lang: str) -> None:
    db.save_session(phone, "awaiting_consent", {"lang": lang})
    send_sms(phone, messages.get("consent", lang))


def _handle_consent(phone: str, word: str, user: dict, now: datetime, lang: str) -> None:
    if word in _YES_WORDS:
        db.update_user(phone, {"consent_date": now.isoformat()})
        _check_location_then_continue(phone, user, {"lang": lang}, now, lang)
    else:
        db.update_user(phone, {"opted_out": True})
        db.clear_session(phone)
        send_sms(phone, messages.get("opted_out", lang))


def _check_location_then_continue(
    phone: str, user: dict, context: dict, now: datetime, lang: str
) -> None:
    context["lang"] = lang
    if user.get("raw_lat"):
        context.setdefault("session_id", str(uuid.uuid4()))
        _start_observation(phone, user, context, now, lang)
    else:
        token = db.create_gps_token(phone)
        gps_url = f"{GPS_BASE_URL}/gps?t={token}"
        db.save_session(phone, "awaiting_location", context)
        send_sms(phone, messages.get("location_request", lang, gps_url=gps_url))


def _handle_location(
    phone: str, body: str, user: dict, context: dict, now: datetime, lang: str
) -> None:
    coords = loc.geocode_cross_street(body)
    if not coords:
        token = db.create_gps_token(phone)
        gps_url = f"{GPS_BASE_URL}/gps?t={token}"
        send_sms(phone, messages.get("location_not_found", lang, gps_url=gps_url))
        return

    raw_lat, raw_lon = coords
    zone = "valley" if loc.is_in_river_valley(raw_lat, raw_lon) else "street"
    fuzzy_lat, fuzzy_lon, method = loc.fuzz_location(raw_lat, raw_lon, "outdoor_street")
    db.update_user_location(phone, "cross_street", body, raw_lat, raw_lon, fuzzy_lat, fuzzy_lon, zone)
    user = db.get_user(phone)
    send_sms(phone, messages.get("location_stored", lang))
    _start_observation(phone, user, context, now, lang)


def _start_observation(
    phone: str, user: dict, context: dict, now: datetime, lang: str
) -> None:
    period = _get_period_date(now)
    is_repeat = db.has_observation_this_period(phone, period)
    context = {
        "lang": lang,
        "session_id": str(uuid.uuid4()),
        "period_date": period,
        "reported_at": now.isoformat(),
        "is_repeat": is_repeat,
    }
    db.save_session(phone, "awaiting_strength", context)
    prefix = messages.get("repeat_prefix", lang) if is_repeat else ""
    send_sms(phone, prefix + messages.get("strength", lang))


def _handle_strength(
    phone: str, word: str, context: dict, now: datetime, lang: str
) -> None:
    if word not in {"1", "2", "3", "4", "5"}:
        send_sms(phone, messages.get("invalid", lang) + messages.get("strength", lang))
        return
    context["strength"] = int(word)
    db.save_session(phone, "awaiting_setting", context)
    send_sms(phone, messages.get("setting", lang))


def _handle_setting(
    phone: str, word: str, context: dict, now: datetime, lang: str
) -> None:
    mapping = {"1": "indoor", "2": "outdoor_street", "3": "outdoor_valley"}
    if word not in mapping:
        send_sms(phone, messages.get("invalid", lang) + messages.get("setting", lang))
        return
    context["indoor_outdoor"] = mapping[word]
    db.save_session(phone, "awaiting_time", context)
    send_sms(phone, messages.get("time", lang))


def _handle_time(
    phone: str, body: str, context: dict, now: datetime, lang: str
) -> None:
    context["observed_at"] = _parse_time(body, now)
    db.save_session(phone, "awaiting_group", context)
    send_sms(phone, messages.get("group", lang))


def _handle_group(
    phone: str, word: str, context: dict, now: datetime, lang: str
) -> None:
    group_size = None
    if word not in _SKIP_WORDS:
        m = re.match(r"(\d+)", word)
        if m:
            group_size = int(m.group(1))
        else:
            send_sms(phone, messages.get("invalid", lang) + messages.get("group", lang))
            return
    context["group_size"] = group_size
    _save_and_complete(phone, context, now, lang)


def _save_and_complete(phone: str, context: dict, now: datetime, lang: str) -> None:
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
    db.save_session(phone, "idle", {"lang": lang})
    send_sms(phone, messages.get("thanks", lang))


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
    fuzzy_lat, fuzzy_lon, method = loc.fuzz_location(lat, lon, "outdoor_street")
    db.update_user_location(phone, "gps", "GPS", lat, lon, fuzzy_lat, fuzzy_lon, zone)

    session = db.get_session(phone)
    context = json.loads(session["context"]) if session else {}
    lang = context.get("lang") or _get_lang(user)
    user = db.get_user(phone)
    now = datetime.now(timezone.utc)

    send_sms(phone, messages.get("location_stored", lang))
    _start_observation(phone, user, context, now, lang)
    return True
