# TJ River Community Odor Reporting System

An SMS-based community reporting tool for residents near the Tijuana River estuary in Imperial Beach, CA. When someone smells an odor, they send a text and are guided through a short conversation that captures the strength, timing, and approximate location — with full privacy protection on the stored data.

Operated by [The Resilient Collective](https://theresilientcollective.org).

---

## How It Works (User Perspective)

A resident texts the reporting number and is walked through these steps:

1. **Language** — New users with US numbers (+1) choose English or Spanish. Mexican numbers (+52) default to Spanish automatically.
2. **Consent** — First-time users are asked to opt in. They can text STOP at any time.
3. **Location** — A one-time GPS link is sent (expires in 15 min). If they prefer, they can type a cross-street instead (e.g., `Palm & 13th` / `Palm y 13th`).
4. **Strength** — Rate the odor 1 (barely noticeable) to 5 (overwhelming).
5. **Setting** — Are you indoors, outside near a street, or outside in the river valley?
6. **Time** — Is this happening right now, or approximately when? (e.g., `2am`, `11:30pm`, `ahora`)
7. **Group size** *(optional)* — How many people are with you? Or reply `skip` / `omitir`.

The language preference is saved permanently — returning users always get messages in their chosen language.

The system records the report and replies with a confirmation. The same resident can report again the next night; observation periods run noon-to-noon.

---

## Architecture

```
Resident (SMS)
      │
      ▼
AWS End User Messaging SMS (Pinpoint v2)
      │  two-way channel
      ▼
SNS Topic ──────────────────────────────────────────────┐
                                                        │
                                                   Lambda (Python 3.12)
                                                        │
                          ┌─────────────────────────────┼──────────────────┐
                          ▼                             ▼                  ▼
                    DynamoDB                    Secrets Manager        API Gateway
                  ┌──────────────┐            (Fernet key)           GET/POST /gps
                  │ odor_users   │                                         │
                  │ odor_sessions│                                    Browser GPS
                  │ odor_gps_    │                                    (gps.html)
                  │   tokens     │
                  │ odor_        │
                  │ observations │
                  └──────────────┘
```

**Privacy protections built in:**
- Phone numbers are SHA-256 hashed for primary keys and Fernet-encrypted for storage — never stored in plaintext.
- Locations are fuzzed before storage: street/indoor reports snap to the nearest road intersection; valley reports get ±200m random jitter.
- The public CSV export contains no phone numbers or raw coordinates.

---

## Prerequisites

| Requirement | Notes |
|---|---|
| AWS account | With permissions to create Lambda, DynamoDB, API Gateway, SNS, IAM, Secrets Manager |
| [Terraform](https://developer.hashicorp.com/terraform/install) ≥ 1.5 | `brew install terraform` on macOS |
| Python 3.12+ | For local builds and the export script |
| AWS CLI | `brew install awscli`, then `aws configure` |
| SMS phone number | See [Get a Phone Number](#1-get-a-phone-number) below |

---

## First-Time Deployment

### 1. Get a Phone Number

Request a **long code (10DLC)** or **toll-free** number with two-way messaging in the AWS console:

1. Go to **AWS Console → End User Messaging SMS → Phone numbers → Request phone number**
2. Choose your number type (toll-free is easiest for getting started)
3. Enable **two-way SMS messaging** (you'll link it to the SNS topic after deploy)
4. Note the **phone number ARN** — it looks like:
   `arn:aws:sms-voice:us-west-2:123456789012:phone-number/phone-xxxxxxxxxxxx`

> **10DLC note:** Long codes serving US numbers require brand and campaign registration (~1–2 weeks). Toll-free numbers can be used immediately but require verification for sustained volume.

### 2. Generate a Fernet Encryption Key

```bash
python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"
```

Copy the output — you'll need it in the next step. Keep it safe; losing it means stored phone numbers cannot be decrypted.

### 3. Configure Terraform Variables

```bash
cd terraform
cp terraform.tfvars.example terraform.tfvars
```

Edit `terraform.tfvars` and fill in:

| Variable | Description |
|---|---|
| `aws_region` | AWS region (default: `us-west-2`) |
| `sms_origination_identity` | Phone number ARN from step 1 |
| `phone_encryption_key` | Fernet key from step 2 |
| `gps_base_url` | See note below — use a placeholder on first deploy |

> **GPS URL chicken-and-egg:** The GPS page URL comes from API Gateway, which doesn't exist until after the first deploy. Use `https://placeholder.example.com` on your first run, then update it after deploy (see step 5).

### 4. Deploy

```bash
./deploy.sh --apply
```

This will:
- Install Python dependencies into `build/`
- Zip Lambda source + dependencies
- Run `terraform apply` (you'll be prompted to confirm)

### 5. Wire Up Two-Way SMS

After deploy, get the SNS topic ARN and your phone number ID, then run:

```bash
# Get the SNS topic ARN from Terraform output
terraform -chdir=terraform output sns_topic_arn

# Get your phone number ID from AWS (not the ARN — the short ID)
aws pinpoint-sms-voice-v2 describe-phone-numbers --query 'PhoneNumbers[*].[PhoneNumberId,PhoneNumber]' --output table

# Link them
aws pinpoint-sms-voice-v2 update-phone-number \
  --phone-number-id phone-xxxxxxxxxxxx \
  --two-way-enabled \
  --two-way-channel-arn arn:aws:sns:us-west-2:123456789012:odor-reporting-sms-inbound
```

### 6. Update the GPS URL (if you used a placeholder)

```bash
# Get the real API Gateway URL
terraform -chdir=terraform output api_gateway_url
```

Update `gps_base_url` in `terraform/terraform.tfvars` with the real value, then redeploy:

```bash
./deploy.sh --apply
```

---

## Secrets & Security

### What's a Secret?

| Value | Where Stored | Why |
|---|---|---|
| Fernet encryption key | AWS Secrets Manager | Encrypts all stored phone numbers — must never be in plaintext env vars or source control |
| Phone numbers | DynamoDB (encrypted + hashed) | Never stored in plaintext |
| Raw GPS coordinates | DynamoDB | Only accessible to operators with DynamoDB access; never in the public export |

### How the Fernet Key Is Managed

Terraform stores the key you provide in **AWS Secrets Manager** under the name `odor-reporting/phone-encryption-key`. Lambda fetches it at cold start via IAM role — it never appears in Lambda environment variables in the console.

To view or update the key in the AWS console:
- Go to **Secrets Manager → odor-reporting/phone-encryption-key**

### Key Rotation

If you need to rotate the encryption key:

1. Generate a new key: `python3 -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`
2. Update the secret in Secrets Manager:
   ```bash
   aws secretsmanager put-secret-value \
     --secret-id odor-reporting/phone-encryption-key \
     --secret-string '{"fernet_key":"NEW_KEY_HERE="}'
   ```
3. **Re-encrypt existing data** before the old key is gone — without this, old encrypted phone numbers become unreadable. Contact a developer before rotating if the system has active users.

### What Goes in Source Control

- `terraform/terraform.tfvars` is **gitignored** — never commit it
- `terraform/terraform.tfstate` is **gitignored** — store it remotely (S3 + DynamoDB lock) for team use
- No secrets should ever appear in committed code

---

## Exporting Data

Run the export script to produce a CSV of all observations with no PII:

```bash
pip install boto3
python3 scripts/export_cleaned.py
# → writes observations_cleaned.csv

# Or upload to S3:
python3 scripts/export_cleaned.py --bucket your-public-bucket
```

The CSV includes: observation ID, period date, observed/reported timestamps, strength (1–5), indoor/outdoor setting, fuzzed coordinates, group size, and whether it was a repeat report for that period. It excludes phone numbers, user IDs, and raw coordinates.

---

## Terraform State (Team Deployments)

By default Terraform stores state locally in `terraform/terraform.tfstate` (gitignored). For a shared team setup, configure an S3 backend:

```hcl
# Add to terraform/main.tf inside the terraform {} block:
backend "s3" {
  bucket         = "your-org-terraform-state"
  key            = "tj-river-odor/terraform.tfstate"
  region         = "us-west-2"
  dynamodb_table = "terraform-locks"
  encrypt        = true
}
```

Create the bucket and DynamoDB table before running `terraform init`.

---

## Redeploying After Code Changes

```bash
./deploy.sh --apply
```

Terraform detects the changed Lambda zip via `source_code_hash` and updates only what changed.

---

## Monitoring

Lambda logs go to CloudWatch Logs under `/aws/lambda/odor-reporting`. To tail them:

```bash
aws logs tail /aws/lambda/odor-reporting --follow
```

Common things to check:
- SMS delivery failures (logged as errors)
- Geocoding timeouts (Nominatim / Overpass API)
- DynamoDB throttling (unlikely on PAY_PER_REQUEST billing)

---

## Cost Estimate

For a community deployment with hundreds of users and dozens of nightly reports:

| Service | Estimated Monthly Cost |
|---|---|
| Lambda | ~$0 (free tier) |
| DynamoDB | ~$0–$2 (on-demand, low volume) |
| API Gateway | ~$0 (free tier) |
| Secrets Manager | ~$0.40/secret/month |
| SNS | ~$0 |
| SMS (outbound) | ~$0.0075/message sent |
| CloudWatch Logs | ~$0 |

Active odor nights with 50 residents each generating 4–5 outbound SMS messages ≈ ~$0.15–$0.20 per night.

---

## Project Structure

```
├── deploy.sh                  # Build + Terraform deployment script
├── requirements.txt           # Python dependencies
├── lambda/
│   ├── handler.py             # Lambda entrypoint (SNS + API Gateway routing)
│   ├── conversation.py        # SMS state machine
│   ├── db.py                  # DynamoDB operations
│   ├── location.py            # Geocoding & location fuzzing
│   ├── config.py              # Environment config & Secrets Manager fetch
│   └── pinpoint_client.py     # SMS send wrapper
├── terraform/
│   ├── main.tf                # All AWS infrastructure
│   ├── variables.tf           # Input variables
│   ├── outputs.tf             # Terraform outputs
│   └── terraform.tfvars.example  # Template — copy to terraform.tfvars
├── web/
│   └── gps.html               # Browser GPS capture page
└── scripts/
    └── export_cleaned.py      # Export anonymized observations to CSV
```
