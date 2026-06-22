terraform {
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.0" }
  }
}

provider "aws" {
  region = var.aws_region
}

# ── DynamoDB tables ────────────────────────────────────────────────────────────

resource "aws_dynamodb_table" "users" {
  name         = "odor_users"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "user_id"

  attribute { name = "user_id"; type = "S" }

  server_side_encryption { enabled = true }
}

resource "aws_dynamodb_table" "sessions" {
  name         = "odor_sessions"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "user_id"

  attribute { name = "user_id"; type = "S" }

  ttl { attribute_name = "ttl"; enabled = true }
  server_side_encryption { enabled = true }
}

resource "aws_dynamodb_table" "gps_tokens" {
  name         = "odor_gps_tokens"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "token"

  attribute { name = "token"; type = "S" }

  ttl { attribute_name = "ttl"; enabled = true }
  server_side_encryption { enabled = true }
}

resource "aws_dynamodb_table" "observations" {
  name         = "odor_observations"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "obs_id"

  attribute { name = "obs_id";      type = "S" }
  attribute { name = "user_id";     type = "S" }
  attribute { name = "period_date"; type = "S" }

  global_secondary_index {
    name            = "user_id-period_date-index"
    hash_key        = "user_id"
    range_key       = "period_date"
    projection_type = "ALL"
  }

  server_side_encryption { enabled = true }
}

# ── IAM role for Lambda ────────────────────────────────────────────────────────

resource "aws_iam_role" "lambda_exec" {
  name = "odor-reporting-lambda"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "lambda.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
}

resource "aws_iam_role_policy" "lambda_policy" {
  role = aws_iam_role.lambda_exec.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Effect   = "Allow"
        Action   = ["logs:CreateLogGroup", "logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "arn:aws:logs:*:*:*"
      },
      {
        Effect = "Allow"
        Action = [
          "dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem",
          "dynamodb:DeleteItem", "dynamodb:Query", "dynamodb:Scan"
        ]
        Resource = [
          aws_dynamodb_table.users.arn,
          aws_dynamodb_table.sessions.arn,
          aws_dynamodb_table.gps_tokens.arn,
          aws_dynamodb_table.observations.arn,
          "${aws_dynamodb_table.observations.arn}/index/*",
        ]
      },
      {
        # AWS End User Messaging SMS (sms-voice v2) — replaces Pinpoint SMS
        Effect   = "Allow"
        Action   = ["sms-voice:SendTextMessage"]
        Resource = "*"
      },
      {
        Effect   = "Allow"
        Action   = ["secretsmanager:GetSecretValue"]
        Resource = aws_secretsmanager_secret.phone_encryption_key.arn
      },
    ]
  })
}

# ── Lambda function ────────────────────────────────────────────────────────────

resource "aws_lambda_function" "odor_handler" {
  function_name    = "odor-reporting"
  filename         = var.lambda_zip_path
  source_code_hash = filebase64sha256(var.lambda_zip_path)
  handler          = "handler.lambda_handler"
  runtime          = "python3.12"
  role             = aws_iam_role.lambda_exec.arn
  timeout          = 30

  environment {
    variables = {
      SMS_ORIGINATION_IDENTITY    = var.sms_origination_identity
      PHONE_ENCRYPTION_SECRET_ARN = aws_secretsmanager_secret.phone_encryption_key.arn
      GPS_BASE_URL                = var.gps_base_url
      EXPORT_BUCKET               = var.export_bucket
    }
  }
}

# ── API Gateway (HTTP API v2) for GPS page ─────────────────────────────────────

resource "aws_apigatewayv2_api" "odor_api" {
  name          = "odor-reporting"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "lambda_integration" {
  api_id                 = aws_apigatewayv2_api.odor_api.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.odor_handler.invoke_arn
  payload_format_version = "2.0"
}

resource "aws_apigatewayv2_route" "get_gps" {
  api_id    = aws_apigatewayv2_api.odor_api.id
  route_key = "GET /gps"
  target    = "integrations/${aws_apigatewayv2_integration.lambda_integration.id}"
}

resource "aws_apigatewayv2_route" "post_gps" {
  api_id    = aws_apigatewayv2_api.odor_api.id
  route_key = "POST /gps"
  target    = "integrations/${aws_apigatewayv2_integration.lambda_integration.id}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.odor_api.id
  name        = "$default"
  auto_deploy = true
}

resource "aws_lambda_permission" "api_gateway" {
  statement_id  = "AllowAPIGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.odor_handler.function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.odor_api.execution_arn}/*/*"
}

# ── Secrets Manager — phone number encryption key ─────────────────────────────

resource "aws_secretsmanager_secret" "phone_encryption_key" {
  name        = "odor-reporting/phone-encryption-key"
  description = "Fernet key for encrypting phone numbers stored in DynamoDB"
}

resource "aws_secretsmanager_secret_version" "phone_encryption_key" {
  secret_id     = aws_secretsmanager_secret.phone_encryption_key.id
  secret_string = jsonencode({ fernet_key = var.phone_encryption_key })
}

# ── SNS topic for End User Messaging two-way SMS → Lambda ─────────────────────
# After `terraform apply`, configure the phone number's two-way channel:
#   aws pinpoint-sms-voice-v2 update-phone-number \
#     --phone-number-id <id> \
#     --two-way-enabled \
#     --two-way-channel-arn <sns_topic_arn output>

resource "aws_sns_topic" "sms_inbound" {
  name = "odor-reporting-sms-inbound"
}

resource "aws_sns_topic_subscription" "lambda_sub" {
  topic_arn = aws_sns_topic.sms_inbound.arn
  protocol  = "lambda"
  endpoint  = aws_lambda_function.odor_handler.arn
}

resource "aws_lambda_permission" "sns" {
  statement_id  = "AllowSNS"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.odor_handler.function_name
  principal     = "sns.amazonaws.com"
  source_arn    = aws_sns_topic.sms_inbound.arn
}
