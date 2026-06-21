variable "aws_region" {
  default = "us-west-2"
}

variable "sms_origination_identity" {
  description = "AWS End User Messaging SMS origination identity: phone number (E.164), phone number ID, phone number ARN, or pool ARN"
}

variable "phone_encryption_key" {
  description = "Fernet key (base64, 32 bytes). Generate: python -c \"from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())\""
  sensitive   = true
}

variable "export_bucket" {
  description = "S3 bucket for public cleaned export CSV"
  default     = ""
}

variable "gps_base_url" {
  description = "HTTPS base URL for the GPS page, e.g. https://odor.resilientservice.mooo.com"
}

variable "lambda_zip_path" {
  description = "Path to the zipped Lambda deployment package"
  default     = "../lambda.zip"
}
