import json
from datetime import datetime, timezone

import pytest

from http_utils import parse_int, parse_moment, respond, to_iso


def test_respond_keeps_unicode():
    reply = respond(400, {"message": "помилка"})
    assert reply["statusCode"] == 400
    assert json.loads(reply["body"]) == {"message": "помилка"}
    assert "помилка" in reply["body"]


def test_parse_moment_accepts_z_and_defaults_to_utc():
    fallback = datetime(2026, 1, 1, tzinfo=timezone.utc)
    assert parse_moment("from", None, fallback) is fallback
    assert parse_moment("from", "2026-12-15T10:00:00Z", fallback) == datetime(2026, 12, 15, 10, tzinfo=timezone.utc)
    assert parse_moment("from", "2026-12-15T12:00:00+02:00", fallback).hour == 10
    with pytest.raises(ValueError):
        parse_moment("from", "yesterday", fallback)


def test_parse_int_bounds():
    assert parse_int("limit", None, 100, 1, 1000) == 100
    assert parse_int("limit", "5", 100, 1, 1000) == 5
    for bad in ("0", "1001", "-1", "abc"):
        with pytest.raises(ValueError):
            parse_int("limit", bad, 100, 1, 1000)


def test_to_iso_has_milliseconds():
    moment = datetime(2026, 12, 15, 10, 0, 0, 123456, tzinfo=timezone.utc)
    assert to_iso(moment) == "2026-12-15T10:00:00.123Z"
