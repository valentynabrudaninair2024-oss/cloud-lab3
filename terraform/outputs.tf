output "api_base_url" {
  value = aws_api_gateway_stage.v1.invoke_url
}

output "readings_url" {
  value = "${aws_api_gateway_stage.v1.invoke_url}/readings"
}

output "uploads_url" {
  value = "${aws_api_gateway_stage.v1.invoke_url}/uploads"
}

output "api_key" {
  value     = aws_api_gateway_api_key.devices.value
  sensitive = true
}

output "queue_url" {
  value = aws_sqs_queue.readings.url
}

output "dlq_url" {
  value = aws_sqs_queue.dlq.url
}

output "snapshot_bucket" {
  value = aws_s3_bucket.snapshots.bucket
}

output "raw_table" {
  value = aws_dynamodb_table.raw.name
}
