"""Lambda, яку запускає черга SQS: перевіряє покази і зберігає їх у дві бази."""
import json
import logging

import storage_raw
import storage_s3
import storage_sql
from rules import OUT_OF_RANGE, BadReading, check_snapshot, normalize

log = logging.getLogger()
log.setLevel(logging.INFO)


def decode(records, failed):
    """Розбирає JSON і впорядковує покази за датчиком і часом."""
    messages = []
    for record in records:
        try:
            body = json.loads(record["body"])
            if not isinstance(body, dict):
                raise ValueError("not an object")
        except ValueError:
            log.warning("skip %s: body is not a JSON object", record["messageId"])
            failed.append(record["messageId"])
            continue
        messages.append((record["messageId"], body))
    messages.sort(key=lambda m: (str(m[1].get("sensor_id")), str(m[1].get("measured_at"))))
    return messages


def to_row(message_id, body, previous):
    if body.get("sensor_type") == "camera":
        result = check_snapshot(body, storage_s3.describe(body.get("object_key", "")))
    else:
        result = normalize(body, previous)
    return {
        "sensor_id": body["sensor_id"],
        "sensor_type": body["sensor_type"],
        "measured_at": body["measured_at"],
        "raw_value": body["value"],
        "raw_unit": body["unit"],
        "lat": body["location"]["lat"],
        "lon": body["location"]["lon"],
        "message_id": message_id,
        "object_key": None,
        **result,
    }


def handler(event, context):
    storage_sql.prepare()
    failed = []
    messages = decode(event.get("Records", []), failed)
    raw_written = storage_raw.put_many(messages)

    last_value = {}
    rows = []
    for message_id, body in messages:
        try:
            sensor_id = body["sensor_id"]
            if sensor_id not in last_value:
                last_value[sensor_id] = storage_sql.last_good_value(sensor_id, body["measured_at"])
            row = to_row(message_id, body, last_value[sensor_id])
        except (BadReading, KeyError, TypeError, ValueError) as exc:
            log.warning("reject %s: %s", message_id, exc)
            failed.append(message_id)
            continue
        if row["status"] != OUT_OF_RANGE:
            last_value[sensor_id] = row["value"]
        rows.append(row)

    saved = storage_sql.save(rows)
    log.info(json.dumps({
        "batch": len(event.get("Records", [])),
        "raw_written": raw_written,
        "saved": saved,
        "duplicates": len(rows) - saved,
        "rejected": len(failed),
        "flagged": sum(1 for r in rows if r["status"] != "ok"),
    }))
    return {"batchItemFailures": [{"itemIdentifier": m} for m in failed]}
