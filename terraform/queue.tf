# Основна черга показів і черга недоставлених повідомлень (DLQ).

resource "aws_sqs_queue" "dlq" {
  name                      = "${local.name}-readings-dlq"
  message_retention_seconds = 14 * 24 * 3600
}

resource "aws_sqs_queue" "readings" {
  name                       = "${local.name}-readings"
  visibility_timeout_seconds = 60 # більше за timeout обробника (50 с)
  message_retention_seconds  = 4 * 24 * 3600
  receive_wait_time_seconds  = 20

  redrive_policy = jsonencode({
    deadLetterTargetArn = aws_sqs_queue.dlq.arn
    maxReceiveCount     = var.max_receive_count
  })
}

resource "aws_sqs_queue_redrive_allow_policy" "dlq" {
  queue_url = aws_sqs_queue.dlq.id

  redrive_allow_policy = jsonencode({
    redrivePermission = "byQueue"
    sourceQueueArns   = [aws_sqs_queue.readings.arn]
  })
}
