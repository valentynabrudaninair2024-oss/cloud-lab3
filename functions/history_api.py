"""GET /sensors/{sensor_id}/history — історія показів датчика."""
from datetime import datetime, timedelta, timezone

import storage_raw
import storage_s3
import storage_sql
from http_utils import parse_int, parse_moment, respond, to_iso

DEFAULT_WINDOW = timedelta(hours=24)
SOURCES = ("sql", "dynamodb")


def read_query(query):
    until = parse_moment("to", query.get("to"), datetime.now(timezone.utc))
    since = parse_moment("from", query.get("from"), until - DEFAULT_WINDOW)
    if since > until:
        raise ValueError("from must be earlier than to")
    limit = parse_int("limit", query.get("limit"), default=100, low=1, high=1000)
    source = query.get("source") or "sql"
    if source not in SOURCES:
        raise ValueError(f"source must be one of {', '.join(SOURCES)}")
    return since, until, limit, source


def handler(event, context):
    sensor_id = (event.get("pathParameters") or {}).get("sensor_id", "")
    try:
        since, until, limit, source = read_query(event.get("queryStringParameters") or {})
    except ValueError as exc:
        return respond(400, {"message": str(exc)})

    if source == "dynamodb":
        rows = storage_raw.history(sensor_id, since, until, limit)
    else:
        storage_sql.prepare()
        rows = storage_sql.history(sensor_id, to_iso(since), to_iso(until), limit)
    return respond(200, [storage_s3.attach_link(r) for r in rows])
