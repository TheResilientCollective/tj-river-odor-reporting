"""
Export anonymized odor observations to CSV and optionally upload to S3.

Public output columns (no phone numbers, no raw coordinates):
  obs_id, period_date, observed_at, reported_at, strength,
  indoor_outdoor, fuzzy_lat, fuzzy_lon, fuzzy_method,
  group_size, is_repeat_period

Usage:
  cd projects/odor_reporting
  python scripts/export_cleaned.py --out observations_public.csv
  python scripts/export_cleaned.py --out observations_public.csv --upload
"""

import argparse
import csv
import io
import os
import sys
from pathlib import Path

import boto3

# Allow importing lambda modules directly
sys.path.insert(0, str(Path(__file__).parent.parent / "lambda"))
import db  # noqa: E402


PUBLIC_COLUMNS = [
    "obs_id",
    "period_date",
    "observed_at",
    "reported_at",
    "strength",
    "indoor_outdoor",
    "fuzzy_lat",
    "fuzzy_lon",
    "fuzzy_method",
    "group_size",
    "is_repeat_period",
]


def export(out_path: Path) -> int:
    rows = db.get_all_observations()
    rows.sort(key=lambda r: r.get("observed_at", ""))

    with open(out_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=PUBLIC_COLUMNS, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({col: row.get(col, "") for col in PUBLIC_COLUMNS})

    return len(rows)


def upload_to_s3(local_path: Path, bucket: str, key: str) -> None:
    s3 = boto3.client("s3")
    s3.upload_file(
        str(local_path),
        bucket,
        key,
        ExtraArgs={"ContentType": "text/csv"},
    )
    print(f"Uploaded to s3://{bucket}/{key}")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="observations_public.csv")
    parser.add_argument("--upload", action="store_true", help="Upload to S3 after export")
    parser.add_argument("--bucket", default=os.environ.get("EXPORT_BUCKET", ""))
    parser.add_argument("--key", default="odor_reports/observations_public.csv")
    args = parser.parse_args()

    out_path = Path(args.out)
    n = export(out_path)
    print(f"Exported {n} observations → {out_path}")

    if args.upload:
        if not args.bucket:
            print("ERROR: --bucket or EXPORT_BUCKET env var required for upload")
            sys.exit(1)
        upload_to_s3(out_path, args.bucket, args.key)


if __name__ == "__main__":
    main()
