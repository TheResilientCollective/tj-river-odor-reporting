#!/usr/bin/env bash
# Build and deploy the Lambda package.
# Usage: ./deploy.sh [--apply]  (omit --apply for a dry-run plan only)
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
BUILD_DIR="$SCRIPT_DIR/build"
ZIP="$SCRIPT_DIR/lambda.zip"

echo "==> Installing dependencies into build/"
rm -rf "$BUILD_DIR"
pip install -q -r "$SCRIPT_DIR/requirements.txt" --target "$BUILD_DIR"

echo "==> Copying Lambda source"
cp "$SCRIPT_DIR/lambda/"*.py "$BUILD_DIR/"
# Embed GPS page alongside the handler for pathlib resolution
mkdir -p "$BUILD_DIR/../web"
cp "$SCRIPT_DIR/web/gps.html" "$BUILD_DIR/../web/gps.html"

echo "==> Zipping"
(cd "$BUILD_DIR" && zip -qr "$ZIP" .)
echo "    → $ZIP ($(du -sh "$ZIP" | cut -f1))"

if [[ "${1:-}" == "--apply" ]]; then
  echo "==> Terraform apply"
  terraform -chdir="$SCRIPT_DIR/terraform" apply -var "lambda_zip_path=$ZIP"
else
  echo "==> Terraform plan (pass --apply to deploy)"
  terraform -chdir="$SCRIPT_DIR/terraform" plan -var "lambda_zip_path=$ZIP"
fi
