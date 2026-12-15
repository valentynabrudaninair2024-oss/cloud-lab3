"""Сирі повідомлення в DynamoDB: ключ sensor_id + measured_at, TTL 30 днів."""
import json
import os
import time
from decimal import Decimal

import boto3
from boto3.dynamodb.conditions import Key

from http_utils import parse_moment, to_iso

_table = boto3.resource("dynamodb").Table(os.environ.get("RAW_TABLE", "telemetry-raw"))
KEEP_SECONDS = int(os.environ.get("RAW_TTL_DAYS", "30")) * 24 * 3600


def _sort_key(moment):
    if isinstance(moment, str):
        moment = parse_moment("measured_at", moment, None)
    return to_iso(moment)


def put_many(messages):
    """messages — список пар (message_id, тіло). Повертає кількість записаних."""
    expires = int(time.time()) + KEEP_SECONDS
    written = 0
    with _table.batch_writer(overwrite_by_pkeys=["sensor_id", "measured_at"]) as batch:
        for message_id, body in messages:
            try:
                item = {
                    "sensor_id": str(body["sensor_id"]),
                    "measured_at": _sort_key(body["measured_at"]),
                }
            except (KeyError, TypeError, ValueError, AttributeError):
                continue
            item.update({
                "message_id": message_id,
                "payload": json.loads(json.dumps(body), parse_float=Decimal),
                "expires_at": expires,
            })
            batch.put_item(Item=item)
            written += 1
    return written


def _plain(value):
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {k: _plain(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_plain(v) for v in value]
    return value


def history(sensor_id, since, until, limit):
    response = _table.query(
        KeyConditionExpression=Key("sensor_id").eq(sensor_id)
        & Key("measured_at").between(_sort_key(since), _sort_key(until)),
        ScanIndexForward=False,
        Limit=limit,
    )
    return [_plain(item["payload"]) for item in response.get("Items", [])]
