"""POST /uploads — видає камері тимчасове посилання для завантаження знімка в S3."""
import json
import re
import uuid
from datetime import datetime, timezone

import storage_s3
from http_utils import respond
from rules import MAX_SNAPSHOT_BYTES, SNAPSHOT_TYPES, snapshot_prefix

SENSOR_ID = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def validate(body):
    if not isinstance(body, dict):
        raise ValueError("body must be a JSON object")
    sensor_id = body.get("sensor_id")
    content_type = body.get("content_type")
    size = body.get("content_length")
    if not isinstance(sensor_id, str) or not SENSOR_ID.match(sensor_id):
        raise ValueError("sensor_id: 1-64 characters, letters, digits, '-' or '_'")
    if content_type not in SNAPSHOT_TYPES:
        raise ValueError(f"content_type must be one of {sorted(SNAPSHOT_TYPES)}")
    if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= MAX_SNAPSHOT_BYTES:
        raise ValueError(f"content_length must be an integer from 1 to {MAX_SNAPSHOT_BYTES}")
    return sensor_id, content_type, size


def new_key(sensor_id, content_type, now=None):
    now = now or datetime.now(timezone.utc)
    ext = SNAPSHOT_TYPES[content_type]
    return f"{snapshot_prefix(sensor_id)}{now:%Y/%m/%d}/{now:%H%M%S}-{uuid.uuid4().hex[:12]}.{ext}"


def handler(event, context):
    try:
        sensor_id, content_type, size = validate(json.loads(event.get("body") or "{}"))
    except ValueError as exc:
        return respond(400, {"message": str(exc)})

    key = new_key(sensor_id, content_type)
    return respond(201, {
        "object_key": key,
        "upload_url": storage_s3.presign_put(key, content_type, size),
        "method": "PUT",
        "headers": {"Content-Type": content_type, "Content-Length": str(size)},
        "expires_in": storage_s3.PUT_TTL,
    })
