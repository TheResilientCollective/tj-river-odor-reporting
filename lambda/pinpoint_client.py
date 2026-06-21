"""AWS End User Messaging SMS client (pinpoint-sms-voice-v2 API)."""

import boto3
import logging

from config import SMS_ORIGINATION_IDENTITY

logger = logging.getLogger(__name__)

# AWS End User Messaging SMS — successor to Pinpoint SMS (deprecated Oct 2026)
_client = boto3.client("pinpoint-sms-voice-v2")


def send_sms(to_number: str, message: str) -> None:
    try:
        _client.send_text_message(
            DestinationPhoneNumber=to_number,
            OriginationIdentity=SMS_ORIGINATION_IDENTITY,
            MessageBody=message,
            MessageType="TRANSACTIONAL",
        )
    except Exception:
        logger.exception("Failed to send SMS to %s", to_number)
        raise
