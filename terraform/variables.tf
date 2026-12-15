variable "region" {
  description = "Регіон AWS, дозволений організацією"
  type        = string
  default     = "eu-north-1"
}

variable "project" {
  description = "Префікс імен усіх ресурсів"
  type        = string
  default     = "telemetry"
}

variable "api_rate_limit" {
  description = "Ліміт запитів за секунду для ключа емулятора"
  type        = number
  default     = 200
}

variable "db_cluster_id" {
  description = "Ідентифікатор кластера Aurora, створеного через express configuration"
  type        = string
  default     = "telemetry-db"
}

variable "db_user" {
  description = "Користувач бази з IAM-автентифікацією (у express configuration це postgres)"
  type        = string
  default     = "postgres"
}

variable "db_name" {
  type    = string
  default = "postgres"
}

variable "worker_max_concurrency" {
  description = "Скільки копій обробника черги може працювати одночасно"
  type        = number
  default     = 2
}

variable "max_receive_count" {
  description = "Після скількох невдалих спроб повідомлення йде в DLQ"
  type        = number
  default     = 3
}

variable "alert_email" {
  description = "Пошта для листів від аларму DLQ (необов'язково)"
  type        = string
  default     = null
}

variable "upload_url_ttl" {
  type    = number
  default = 60
}

variable "download_url_ttl" {
  type    = number
  default = 300
}

variable "retention_days" {
  description = "Скільки днів зберігати сирі дані в DynamoDB і знімки в S3"
  type        = number
  default     = 30
}

variable "log_retention_days" {
  type    = number
  default = 7
}
