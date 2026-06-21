"""
Lambda entrypoint.

Routes:
  SNS record (from Pinpoint two-way SMS) → conversation.handle_incoming()
  API Gateway GET  /gps                   → serve gps.html
  API Gateway POST /gps                   → conversation.handle_gps_submission()
"""

import base64
import json
import logging
import os
import pathlib

import conversation

logger = logging.getLogger()
logger.setLevel(logging.INFO)

_GPS_HTML = (pathlib.Path(__file__).parent.parent / "web" / "gps.html").read_text()


def lambda_handler(event: dict, context) -> dict:
    # ── Pinpoint / SNS two-way SMS ─────────────────────────────────────────────
    if "Records" in event:
        for record in event["Records"]:
            if record.get("EventSource") == "aws:sns":
                _handle_sns_record(record)
        return {"statusCode": 200}

    # ── API Gateway ────────────────────────────────────────────────────────────
    method = event.get("requestContext", {}).get("http", {}).get("method") or event.get("httpMethod", "")
    path = event.get("requestContext", {}).get("http", {}).get("path") or event.get("path", "")

    if path.rstrip("/") == "/gps":
        if method == "GET":
            return _serve_gps_page()
        if method == "POST":
            return _handle_gps_post(event)

    return {"statusCode": 404, "body": "Not found"}


def _handle_sns_record(record: dict) -> None:
    try:
        msg = json.loads(record["Sns"]["Message"])
        phone = msg.get("originationNumber", "")
        body = msg.get("messageBody", "")
        if phone and body:
            logger.info("SMS from %s (len=%d)", _mask(phone), len(body))
            conversation.handle_incoming(phone, body)
    except Exception:
        logger.exception("Error processing SNS record")


def _serve_gps_page() -> dict:
    return {
        "statusCode": 200,
        "headers": {
            "Content-Type": "text/html; charset=utf-8",
            "Cache-Control": "no-store",
        },
        "body": _GPS_HTML,
    }


def _handle_gps_post(event: dict) -> dict:
    try:
        raw = event.get("body", "") or ""
        if event.get("isBase64Encoded"):
            raw = base64.b64decode(raw).decode()
        payload = json.loads(raw)
        token = payload.get("token", "")
        lat = float(payload["lat"])
        lon = float(payload["lon"])
    except (KeyError, ValueError, json.JSONDecodeError):
        return {"statusCode": 400, "body": json.dumps({"error": "Invalid payload"})}

    ok = conversation.handle_gps_submission(token, lat, lon)
    if ok:
        return {"statusCode": 200, "body": json.dumps({"status": "ok"})}
    return {"statusCode": 410, "body": json.dumps({"error": "Token expired or invalid"})}


def _mask(phone: str) -> str:
    return phone[:4] + "****" + phone[-2:] if len(phone) > 6 else "****"
