"""Спільні дрібниці для функцій за API Gateway."""
import json
from datetime import datetime, timezone


def respond(status: int, payload) -> dict:
    return {
        "statusCode": status,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps(payload, ensure_ascii=False),
    }


def parse_moment(name: str, raw, fallback: datetime) -> datetime:
    if raw in (None, ""):
        return fallback
    try:
        moment = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        raise ValueError(f"{name}: expected ISO 8601, e.g. 2026-12-15T10:00:00Z")
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def parse_int(name: str, raw, default: int, low: int, high: int) -> int:
    if raw in (None, ""):
        return default
    if not str(raw).isdigit() or not low <= int(raw) <= high:
        raise ValueError(f"{name}: expected an integer from {low} to {high}")
    return int(raw)


def to_iso(moment: datetime) -> str:
    """UTC-час з мілісекундами: 2026-12-15T10:00:00.123Z."""
    moment = moment.astimezone(timezone.utc)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"
