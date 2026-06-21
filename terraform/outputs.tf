output "api_gateway_url" {
  value       = aws_apigatewayv2_stage.default.invoke_url
  description = "Base URL for API Gateway — set this as GPS_BASE_URL in Lambda env"
}

output "sns_topic_arn" {
  value       = aws_sns_topic.sms_inbound.arn
  description = "Pass to: aws pinpoint-sms-voice-v2 update-phone-number --phone-number-id <id> --two-way-enabled --two-way-channel-arn <this>"
}

output "lambda_function_name" {
  value = aws_lambda_function.odor_handler.function_name
}

output "observations_table" {
  value = aws_dynamodb_table.observations.name
}
