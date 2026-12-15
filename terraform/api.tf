# REST API: POST /readings -> SQS напряму, POST /uploads і GET /sensors/{id}/history -> Lambda.

resource "aws_api_gateway_rest_api" "api" {
  name        = "${local.name}-api"
  description = "Telemetry intake for lab 3"

  endpoint_configuration {
    types = ["REGIONAL"]
  }
}

resource "aws_api_gateway_request_validator" "body" {
  rest_api_id           = aws_api_gateway_rest_api.api.id
  name                  = "validate-body"
  validate_request_body = true
}

resource "aws_api_gateway_model" "reading" {
  rest_api_id  = aws_api_gateway_rest_api.api.id
  name         = "Reading"
  content_type = "application/json"
  schema       = file("${path.module}/../schema/reading.json")
}

resource "aws_api_gateway_model" "upload_request" {
  rest_api_id  = aws_api_gateway_rest_api.api.id
  name         = "UploadRequest"
  content_type = "application/json"
  schema       = file("${path.module}/../schema/upload_request.json")
}

resource "aws_api_gateway_gateway_response" "bad_body" {
  rest_api_id   = aws_api_gateway_rest_api.api.id
  response_type = "BAD_REQUEST_BODY"
  status_code   = "400"

  response_templates = {
    "application/json" = "{\"message\": \"Invalid request body\", \"details\": \"$context.error.validationErrorString\"}"
  }
}

# ---------- POST /readings -> SQS (без коду) ----------

resource "aws_iam_role" "api_to_sqs" {
  name = "${local.name}-api-to-sqs"

  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "apigateway.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "api_to_sqs" {
  role = aws_iam_role.api_to_sqs.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect   = "Allow"
      Action   = "sqs:SendMessage"
      Resource = aws_sqs_queue.readings.arn
    }]
  })
}

resource "aws_api_gateway_resource" "readings" {
  rest_api_id = aws_api_gateway_rest_api.api.id
  parent_id   = aws_api_gateway_rest_api.api.root_resource_id
  path_part   = "readings"
}

resource "aws_api_gateway_method" "post_reading" {
  rest_api_id          = aws_api_gateway_rest_api.api.id
  resource_id          = aws_api_gateway_resource.readings.id
  http_method          = "POST"
  authorization        = "NONE"
  api_key_required     = true
  request_validator_id = aws_api_gateway_request_validator.body.id
  request_models       = { "application/json" = aws_api_gateway_model.reading.name }
}

resource "aws_api_gateway_integration" "to_sqs" {
  rest_api_id             = aws_api_gateway_rest_api.api.id
  resource_id             = aws_api_gateway_resource.readings.id
  http_method             = aws_api_gateway_method.post_reading.http_method
  type                    = "AWS"
  integration_http_method = "POST"
  uri                     = "arn:aws:apigateway:${var.region}:sqs:path/${local.account_id}/${aws_sqs_queue.readings.name}"
  credentials             = aws_iam_role.api_to_sqs.arn
  passthrough_behavior    = "NEVER"

  request_parameters = {
    "integration.request.header.Content-Type" = "'application/x-www-form-urlencoded'"
  }

  request_templates = {
    "application/json" = "Action=SendMessage&MessageBody=$util.urlEncode($input.body)"
  }
}

resource "aws_api_gateway_method_response" "reading_202" {
  rest_api_id = aws_api_gateway_rest_api.api.id
  resource_id = aws_api_gateway_resource.readings.id
  http_method = aws_api_gateway_method.post_reading.http_method
  status_code = "202"
}

resource "aws_api_gateway_method_response" "reading_503" {
  rest_api_id = aws_api_gateway_rest_api.api.id
  resource_id = aws_api_gateway_resource.readings.id
  http_method = aws_api_gateway_method.post_reading.http_method
  status_code = "503"
}

resource "aws_api_gateway_integration_response" "reading_202" {
  rest_api_id = aws_api_gateway_rest_api.api.id
  resource_id = aws_api_gateway_resource.readings.id
  http_method = aws_api_gateway_method.post_reading.http_method
  status_code = aws_api_gateway_method_response.reading_202.status_code

  response_templates = {
    "application/json" = "{\"accepted\": true, \"message_id\": \"$input.path('$.SendMessageResponse.SendMessageResult.MessageId')\"}"
  }

  depends_on = [aws_api_gateway_integration.to_sqs]
}

resource "aws_api_gateway_integration_response" "reading_503" {
  rest_api_id       = aws_api_gateway_rest_api.api.id
  resource_id       = aws_api_gateway_resource.readings.id
  http_method       = aws_api_gateway_method.post_reading.http_method
  status_code       = aws_api_gateway_method_response.reading_503.status_code
  selection_pattern = "[45]\\d{2}"

  response_templates = {
    "application/json" = "{\"accepted\": false, \"message\": \"Queue is unavailable, retry later\"}"
  }

  depends_on = [aws_api_gateway_integration.to_sqs]
}

# ---------- POST /uploads -> Lambda upload ----------

resource "aws_api_gateway_resource" "uploads" {
  rest_api_id = aws_api_gateway_rest_api.api.id
  parent_id   = aws_api_gateway_rest_api.api.root_resource_id
  path_part   = "uploads"
}

resource "aws_api_gateway_method" "post_upload" {
  rest_api_id          = aws_api_gateway_rest_api.api.id
  resource_id          = aws_api_gateway_resource.uploads.id
  http_method          = "POST"
  authorization        = "NONE"
  api_key_required     = true
  request_validator_id = aws_api_gateway_request_validator.body.id
  request_models       = { "application/json" = aws_api_gateway_model.upload_request.name }
}

resource "aws_api_gateway_integration" "upload" {
  rest_api_id             = aws_api_gateway_rest_api.api.id
  resource_id             = aws_api_gateway_resource.uploads.id
  http_method             = aws_api_gateway_method.post_upload.http_method
  type                    = "AWS_PROXY"
  integration_http_method = "POST"
  uri                     = aws_lambda_function.fn["upload"].invoke_arn
}

# ---------- GET /sensors/{sensor_id}/history -> Lambda history ----------

resource "aws_api_gateway_resource" "sensors" {
  rest_api_id = aws_api_gateway_rest_api.api.id
  parent_id   = aws_api_gateway_rest_api.api.root_resource_id
  path_part   = "sensors"
}

resource "aws_api_gateway_resource" "sensor" {
  rest_api_id = aws_api_gateway_rest_api.api.id
  parent_id   = aws_api_gateway_resource.sensors.id
  path_part   = "{sensor_id}"
}

resource "aws_api_gateway_resource" "history" {
  rest_api_id = aws_api_gateway_rest_api.api.id
  parent_id   = aws_api_gateway_resource.sensor.id
  path_part   = "history"
}

resource "aws_api_gateway_method" "get_history" {
  rest_api_id      = aws_api_gateway_rest_api.api.id
  resource_id      = aws_api_gateway_resource.history.id
  http_method      = "GET"
  authorization    = "NONE"
  api_key_required = true

  request_parameters = {
    "method.request.path.sensor_id" = true
  }
}

resource "aws_api_gateway_integration" "history" {
  rest_api_id             = aws_api_gateway_rest_api.api.id
  resource_id             = aws_api_gateway_resource.history.id
  http_method             = aws_api_gateway_method.get_history.http_method
  type                    = "AWS_PROXY"
  integration_http_method = "POST"
  uri                     = aws_lambda_function.fn["history"].invoke_arn
}

resource "aws_lambda_permission" "api" {
  for_each = {
    upload  = "POST/uploads"
    history = "GET/sensors/*/history"
  }

  statement_id  = "AllowApiGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.fn[each.key].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_api_gateway_rest_api.api.execution_arn}/*/${each.value}"
}

# ---------- Розгортання, стадія v1, ключ і ліміти ----------

resource "aws_api_gateway_deployment" "api" {
  rest_api_id = aws_api_gateway_rest_api.api.id

  triggers = {
    redeploy = sha1(jsonencode([
      file("${path.module}/../schema/reading.json"),
      file("${path.module}/../schema/upload_request.json"),
      aws_api_gateway_method.post_reading,
      aws_api_gateway_integration.to_sqs,
      aws_api_gateway_integration_response.reading_202,
      aws_api_gateway_integration_response.reading_503,
      aws_api_gateway_gateway_response.bad_body,
      aws_api_gateway_method.post_upload,
      aws_api_gateway_integration.upload,
      aws_api_gateway_method.get_history,
      aws_api_gateway_integration.history,
    ]))
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_api_gateway_stage" "v1" {
  rest_api_id   = aws_api_gateway_rest_api.api.id
  deployment_id = aws_api_gateway_deployment.api.id
  stage_name    = "v1"
}

resource "aws_api_gateway_api_key" "devices" {
  name = "${local.name}-devices"
}

resource "aws_api_gateway_usage_plan" "devices" {
  name = "${local.name}-devices"

  api_stages {
    api_id = aws_api_gateway_rest_api.api.id
    stage  = aws_api_gateway_stage.v1.stage_name
  }

  throttle_settings {
    rate_limit  = var.api_rate_limit
    burst_limit = var.api_rate_limit * 2
  }
}

resource "aws_api_gateway_usage_plan_key" "devices" {
  key_id        = aws_api_gateway_api_key.devices.id
  key_type      = "API_KEY"
  usage_plan_id = aws_api_gateway_usage_plan.devices.id
}
