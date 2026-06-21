"""DynamoDB operations for odor reporting."""

import hashlib
import json
import time
import uuid
from datetime import datetime, timezone
from typing import Any

import boto3
from cryptography.fernet import Fernet

from config import (
    USERS_TABLE,
    OBSERVATIONS_TABLE,
    SESSIONS_TABLE,
    GPS_TOKENS_TABLE,
    SESSION_TTL_SECONDS,
    GPS_TOKEN_TTL_SECONDS,
    PHONE_ENCRYPTION_KEY,
)

_dynamodb = boto3.resource("dynamodb")
_fernet = Fernet(PHONE_ENCRYPTION_KEY.encode())

users = _dynamodb.Table(USERS_TABLE)
observations = _dynamodb.Table(OBSERVATIONS_TABLE)
sessions = _dynamodb.Table(SESSIONS_TABLE)
gps_tokens = _dynamodb.Table(GPS_TOKENS_TABLE)


def hash_phone(phone: str) -> str:
    return hashlib.sha256(phone.encode()).hexdigest()


def encrypt_phone(phone: str) -> str:
    return _fernet.encrypt(phone.encode()).decode()


def decrypt_phone(enc: str) -> str:
    return _fernet.decrypt(enc.encode()).decode()


# ── Users ──────────────────────────────────────────────────────────────────────

def get_user(phone: str) -> dict | None:
    resp = users.get_item(Key={"user_id": hash_phone(phone)})
    return resp.get("Item")


def create_user(phone: str) -> dict:
    now = datetime.now(timezone.utc).isoformat()
    item = {
        "user_id": hash_phone(phone),
        "phone_enc": encrypt_phone(phone),
        "opted_out": False,
        "consent_date": None,
        "location_type": None,   # "gps" | "cross_street"
        "location_text": None,   # raw user input or "GPS"
        "raw_lat": None,
        "raw_lon": None,
        "fuzzy_lat": None,
        "fuzzy_lon": None,
        "location_zone": None,   # "valley" | "street" | "indoor"
        "created_at": now,
        "last_active": now,
    }
    users.put_item(Item=item)
    return item


def update_user(phone: str, updates: dict[str, Any]) -> None:
    user_id = hash_phone(phone)
    updates["last_active"] = datetime.now(timezone.utc).isoformat()
    expr = "SET " + ", ".join(f"#{k} = :{k}" for k in updates)
    names = {f"#{k}": k for k in updates}
    values = {f":{k}": v for k, v in updates.items()}
    users.update_item(
        Key={"user_id": user_id},
        UpdateExpression=expr,
        ExpressionAttributeNames=names,
        ExpressionAttributeValues=values,
    )


def update_user_location(
    phone: str,
    location_type: str,
    location_text: str,
    raw_lat: float,
    raw_lon: float,
    fuzzy_lat: float,
    fuzzy_lon: float,
    location_zone: str,
) -> None:
    update_user(phone, {
        "location_type": location_type,
        "location_text": location_text,
        "raw_lat": str(raw_lat),
        "raw_lon": str(raw_lon),
        "fuzzy_lat": str(fuzzy_lat),
        "fuzzy_lon": str(fuzzy_lon),
        "location_zone": location_zone,
    })


# ── Sessions ───────────────────────────────────────────────────────────────────

def get_session(phone: str) -> dict | None:
    resp = sessions.get_item(Key={"user_id": hash_phone(phone)})
    item = resp.get("Item")
    if item and int(item.get("ttl", 0)) < int(time.time()):
        return None
    return item


def save_session(phone: str, state: str, context: dict) -> None:
    now = datetime.now(timezone.utc).isoformat()
    sessions.put_item(Item={
        "user_id": hash_phone(phone),
        "state": state,
        "context": json.dumps(context),
        "session_id": context.get("session_id", str(uuid.uuid4())),
        "updated_at": now,
        "ttl": int(time.time()) + SESSION_TTL_SECONDS,
    })


def clear_session(phone: str) -> None:
    sessions.delete_item(Key={"user_id": hash_phone(phone)})


# ── GPS Tokens ─────────────────────────────────────────────────────────────────

def create_gps_token(phone: str) -> str:
    token = str(uuid.uuid4()).replace("-", "")
    gps_tokens.put_item(Item={
        "token": token,
        "user_id": hash_phone(phone),
        "phone_enc": encrypt_phone(phone),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "ttl": int(time.time()) + GPS_TOKEN_TTL_SECONDS,
    })
    return token


def consume_gps_token(token: str) -> str | None:
    """Return decrypted phone and delete the token (single-use)."""
    resp = gps_tokens.get_item(Key={"token": token})
    item = resp.get("Item")
    if not item or int(item.get("ttl", 0)) < int(time.time()):
        return None
    gps_tokens.delete_item(Key={"token": token})
    return decrypt_phone(item["phone_enc"])


# ── Observations ───────────────────────────────────────────────────────────────

def save_observation(
    phone: str,
    period_date: str,
    session_id: str,
    observed_at: str,
    reported_at: str,
    strength: int,
    indoor_outdoor: str,
    raw_lat: float | None,
    raw_lon: float | None,
    fuzzy_lat: float | None,
    fuzzy_lon: float | None,
    fuzzy_method: str | None,
    group_size: int | None,
    is_repeat_period: bool,
) -> str:
    obs_id = str(uuid.uuid4())
    item: dict[str, Any] = {
        "obs_id": obs_id,
        "user_id": hash_phone(phone),
        "period_date": period_date,
        "session_id": session_id,
        "observed_at": observed_at,
        "reported_at": reported_at,
        "strength": strength,
        "indoor_outdoor": indoor_outdoor,
        "is_repeat_period": is_repeat_period,
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if raw_lat is not None:
        item["raw_lat"] = str(raw_lat)
        item["raw_lon"] = str(raw_lon)
    if fuzzy_lat is not None:
        item["fuzzy_lat"] = str(fuzzy_lat)
        item["fuzzy_lon"] = str(fuzzy_lon)
        item["fuzzy_method"] = fuzzy_method
    if group_size is not None:
        item["group_size"] = group_size
    observations.put_item(Item=item)
    return obs_id


def has_observation_this_period(phone: str, period_date: str) -> bool:
    user_id = hash_phone(phone)
    resp = observations.query(
        IndexName="user_id-period_date-index",
        KeyConditionExpression="user_id = :uid AND period_date = :pd",
        ExpressionAttributeValues={":uid": user_id, ":pd": period_date},
        Limit=1,
    )
    return bool(resp.get("Items"))


def get_all_observations() -> list[dict]:
    """Full scan — used only by export script."""
    items = []
    resp = observations.scan()
    items.extend(resp["Items"])
    while "LastEvaluatedKey" in resp:
        resp = observations.scan(ExclusiveStartKey=resp["LastEvaluatedKey"])
        items.extend(resp["Items"])
    return items
