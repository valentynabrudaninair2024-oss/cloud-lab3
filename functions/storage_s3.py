"""Знімки камери в S3 і підписані посилання на них."""
import os

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

BUCKET = os.environ.get("SNAPSHOT_BUCKET", "")
REGION = os.environ.get("AWS_REGION", "eu-north-1")
PUT_TTL = int(os.environ.get("UPLOAD_URL_TTL", "60"))
GET_TTL = int(os.environ.get("DOWNLOAD_URL_TTL", "300"))

_s3 = None


def s3():
    # Регіональний ендпоінт, щоб підписане посилання одразу вело в потрібний регіон.
    global _s3
    if _s3 is None:
        _s3 = boto3.client(
            "s3",
            region_name=REGION,
            endpoint_url=f"https://s3.{REGION}.amazonaws.com",
            config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
        )
    return _s3


def presign_put(key, content_type, size):
    return s3().generate_presigned_url(
        "put_object",
        Params={"Bucket": BUCKET, "Key": key, "ContentType": content_type, "ContentLength": size},
        ExpiresIn=PUT_TTL,
    )


def presign_get(key):
    return s3().generate_presigned_url("get_object", Params={"Bucket": BUCKET, "Key": key}, ExpiresIn=GET_TTL)


def describe(key):
    """Розмір і тип файла або None, якщо файла немає."""
    try:
        meta = s3().head_object(Bucket=BUCKET, Key=key)
    except ClientError as exc:
        if exc.response["Error"]["Code"] in ("404", "NoSuchKey", "NotFound"):
            return None
        raise
    return {"size": meta["ContentLength"], "content_type": meta.get("ContentType")}


def attach_link(row):
    key = row.pop("object_key", None)
    if key:
        row["object_key"] = key
        row["image_url"] = presign_get(key)
        row["image_url_expires_in"] = GET_TTL
    return row
