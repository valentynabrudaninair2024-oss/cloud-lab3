# Три Lambda-функції з одного архіву: worker (черга), history і upload (за API Gateway).

data "archive_file" "code" {
  type        = "zip"
  source_dir  = "${path.module}/../functions"
  output_path = "${path.module}/build/functions.zip"
  excludes    = ["__pycache__"]
}

locals {
  function_names    = toset(["worker", "history", "upload"])
  snapshots_objects = "${aws_s3_bucket.snapshots.arn}/camera/*"

  db_env = {
    DB_HOST = data.aws_rds_cluster.db.endpoint
    DB_PORT = data.aws_rds_cluster.db.port
    DB_USER = var.db_user
    DB_NAME = var.db_name
  }

  functions = {
    worker = {
      handler = "worker.handler"
      timeout = 50
      memory  = 256
      env = merge(local.db_env, {
        RAW_TABLE       = aws_dynamodb_table.raw.name
        RAW_TTL_DAYS    = var.retention_days
        SNAPSHOT_BUCKET = aws_s3_bucket.snapshots.bucket
      })
    }
    history = {
      handler = "history_api.handler"
      timeout = 29
      memory  = 256
      env = merge(local.db_env, {
        RAW_TABLE        = aws_dynamodb_table.raw.name
        SNAPSHOT_BUCKET  = aws_s3_bucket.snapshots.bucket
        DOWNLOAD_URL_TTL = var.download_url_ttl
      })
    }
    upload = {
      handler = "upload_api.handler"
      timeout = 10
      memory  = 128
      env = {
        SNAPSHOT_BUCKET = aws_s3_bucket.snapshots.bucket
        UPLOAD_URL_TTL  = var.upload_url_ttl
      }
    }
  }

  # Права кожної функції — лише те, що їй справді потрібно.
  permissions = {
    worker = [
      { actions = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"], resources = [aws_sqs_queue.readings.arn] },
      { actions = ["rds-db:connect"], resources = [local.db_user_arn] },
      { actions = ["dynamodb:BatchWriteItem", "dynamodb:PutItem"], resources = [aws_dynamodb_table.raw.arn] },
      { actions = ["s3:GetObject"], resources = [local.snapshots_objects] },
      { actions = ["s3:ListBucket"], resources = [aws_s3_bucket.snapshots.arn] },
    ]
    history = [
      { actions = ["rds-db:connect"], resources = [local.db_user_arn] },
      { actions = ["dynamodb:Query"], resources = [aws_dynamodb_table.raw.arn] },
      { actions = ["s3:GetObject"], resources = [local.snapshots_objects] },
    ]
    upload = [
      { actions = ["s3:PutObject"], resources = [local.snapshots_objects] },
    ]
  }
}

data "aws_iam_policy_document" "lambda_trust" {
  statement {
    actions = ["sts:AssumeRole"]

    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "fn" {
  for_each           = local.function_names
  name               = "${local.name}-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.lambda_trust.json
}

resource "aws_cloudwatch_log_group" "fn" {
  for_each          = local.function_names
  name              = "/aws/lambda/${local.name}-${each.key}"
  retention_in_days = var.log_retention_days
}

data "aws_iam_policy_document" "fn" {
  for_each = local.function_names

  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.fn[each.key].arn}:*"]
  }

  dynamic "statement" {
    for_each = local.permissions[each.key]
    content {
      actions   = statement.value.actions
      resources = statement.value.resources
    }
  }
}

resource "aws_iam_role_policy" "fn" {
  for_each = local.function_names
  role     = aws_iam_role.fn[each.key].id
  policy   = data.aws_iam_policy_document.fn[each.key].json
}

resource "aws_lambda_function" "fn" {
  for_each         = local.function_names
  function_name    = "${local.name}-${each.key}"
  role             = aws_iam_role.fn[each.key].arn
  runtime          = "python3.12"
  architectures    = ["arm64"]
  handler          = local.functions[each.key].handler
  timeout          = local.functions[each.key].timeout
  memory_size      = local.functions[each.key].memory
  filename         = data.archive_file.code.output_path
  source_code_hash = data.archive_file.code.output_base64sha256

  environment {
    variables = { for k, v in local.functions[each.key].env : k => tostring(v) }
  }

  depends_on = [aws_cloudwatch_log_group.fn, aws_iam_role_policy.fn]
}

# Черга сама запускає worker пакетами до 50 повідомлень.
resource "aws_lambda_event_source_mapping" "worker" {
  event_source_arn                   = aws_sqs_queue.readings.arn
  function_name                      = aws_lambda_function.fn["worker"].arn
  batch_size                         = 50
  maximum_batching_window_in_seconds = 2
  function_response_types            = ["ReportBatchItemFailures"]

  scaling_config {
    maximum_concurrency = var.worker_max_concurrency
  }
}
