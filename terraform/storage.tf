# Сховища: Aurora PostgreSQL (оброблені дані), DynamoDB (сирі дані), S3 (знімки камери).

# ---------- Aurora PostgreSQL ----------
# На Free Plan кластер Aurora можна створити лише в режимі express configuration
# (див. README, крок «Створити базу»). Terraform його не створює, а лише знаходить
# за ідентифікатором і бере звідти адресу та ресурс для IAM-доступу.

data "aws_rds_cluster" "db" {
  cluster_identifier = var.db_cluster_id
}

locals {
  db_user_arn = "arn:aws:rds-db:${var.region}:${local.account_id}:dbuser:${data.aws_rds_cluster.db.cluster_resource_id}/${var.db_user}"
}

# ---------- DynamoDB ----------

resource "aws_dynamodb_table" "raw" {
  name         = "${local.name}-raw"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "sensor_id"
  range_key    = "measured_at"

  attribute {
    name = "sensor_id"
    type = "S"
  }

  attribute {
    name = "measured_at"
    type = "S"
  }

  ttl {
    attribute_name = "expires_at"
    enabled        = true
  }
}

# ---------- S3 для знімків ----------

resource "aws_s3_bucket" "snapshots" {
  bucket        = "${local.name}-snapshots-${local.account_id}"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "snapshots" {
  bucket                  = aws_s3_bucket.snapshots.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_ownership_controls" "snapshots" {
  bucket = aws_s3_bucket.snapshots.id

  rule {
    object_ownership = "BucketOwnerEnforced"
  }
}

resource "aws_s3_bucket_server_side_encryption_configuration" "snapshots" {
  bucket = aws_s3_bucket.snapshots.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_lifecycle_configuration" "snapshots" {
  bucket = aws_s3_bucket.snapshots.id

  rule {
    id     = "delete-old-snapshots"
    status = "Enabled"

    filter {
      prefix = "camera/"
    }

    expiration {
      days = var.retention_days
    }

    abort_incomplete_multipart_upload {
      days_after_initiation = 1
    }
  }
}

resource "aws_s3_bucket_policy" "snapshots" {
  bucket = aws_s3_bucket.snapshots.id

  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "HttpsOnly"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.snapshots.arn, "${aws_s3_bucket.snapshots.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })

  depends_on = [aws_s3_bucket_public_access_block.snapshots]
}
