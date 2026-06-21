import os

# AWS End User Messaging SMS — the OriginationIdentity can be a phone number
# (E.164), phone number ID, phone number ARN, or pool ARN.
SMS_ORIGINATION_IDENTITY = os.environ["SMS_ORIGINATION_IDENTITY"]

USERS_TABLE = os.environ.get("USERS_TABLE", "odor_users")
OBSERVATIONS_TABLE = os.environ.get("OBSERVATIONS_TABLE", "odor_observations")
SESSIONS_TABLE = os.environ.get("SESSIONS_TABLE", "odor_sessions")
GPS_TOKENS_TABLE = os.environ.get("GPS_TOKENS_TABLE", "odor_gps_tokens")

EXPORT_BUCKET = os.environ.get("EXPORT_BUCKET", "")
PHONE_ENCRYPTION_KEY = os.environ["PHONE_ENCRYPTION_KEY"]  # Fernet key, base64

GPS_BASE_URL = os.environ["GPS_BASE_URL"]  # https://odor.resilientservice.mooo.com

LOCAL_TZ = "America/Los_Angeles"
SESSION_TTL_SECONDS = 7200       # 2 hours of inactivity
GPS_TOKEN_TTL_SECONDS = 900      # GPS link expires in 15 min

# River Valley approximate bounding box (Imperial Beach / TJ River Valley)
RIVER_VALLEY_BOUNDS = {
    "lat_min": 32.540,
    "lat_max": 32.590,
    "lon_min": -117.110,
    "lon_max": -117.000,
}
VALLEY_JITTER_METERS = 200

GEOCODE_USER_AGENT = "TJRiverOdorReporting/1.0 (david.valentine@gmail.com)"

# Opt-out keywords that carriers handle automatically — mirror in logic too
OPT_OUT_KEYWORDS = {"stop", "stopall", "unsubscribe", "cancel", "end", "quit"}
OPT_IN_KEYWORDS = {"start", "yes", "unstop", "join"}
