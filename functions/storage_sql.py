"""Робота з Aurora PostgreSQL (express configuration, Free Plan).

Кластер доступний через internet access gateway лише з IAM-автентифікацією:
замість пароля функція щоразу генерує короткоживучий токен (15 хв).
Драйвер pg8000 — чистий Python, лежить у functions/vendor (див. README).
"""
import os
import ssl
import sys
import time
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "vendor"))

import boto3  # noqa: E402
import pg8000.native  # noqa: E402

HOST = os.environ.get("DB_HOST", "")
PORT = int(os.environ.get("DB_PORT", "5432"))
USER = os.environ.get("DB_USER", "postgres")
DATABASE = os.environ.get("DB_NAME", "postgres")
REGION = os.environ.get("AWS_REGION", "eu-north-1")
CA_BUNDLE = os.path.join(HERE, "vendor", "rds-ca.pem")
DDL_PATH = os.path.join(HERE, "schema.sql")

_rds = boto3.client("rds", region_name=REGION)
_conn = None
_conn_born = 0.0
_prepared = False
MAX_CONN_AGE = 10 * 60  # перепідключення раніше, ніж спливе токен

FIELDS = (
    "sensor_id", "measured_at", "sensor_type", "value", "unit", "raw_value", "raw_unit",
    "delta", "status", "lat", "lon", "message_id", "object_key",
)


def _ssl_context():
    ctx = ssl.create_default_context()
    if os.path.exists(CA_BUNDLE):
        ctx.load_verify_locations(CA_BUNDLE)
    return ctx


def _connect():
    """Нове з'єднання; якщо база на автопаузі, чекає, поки вона прокинеться."""
    last_error = None
    for attempt in range(8):
        token = _rds.generate_db_auth_token(DBHostname=HOST, Port=PORT, DBUsername=USER, Region=REGION)
        try:
            return pg8000.native.Connection(
                user=USER, password=token, host=HOST, port=PORT, database=DATABASE,
                ssl_context=_ssl_context(), timeout=20,
            )
        except (pg8000.native.InterfaceError, pg8000.native.DatabaseError, OSError) as exc:
            last_error = exc
            time.sleep(min(2 + attempt * 2, 8))
    raise RuntimeError(f"cannot connect to Aurora: {last_error}")


def _db():
    global _conn, _conn_born
    if _conn is None or time.time() - _conn_born > MAX_CONN_AGE:
        if _conn is not None:
            try:
                _conn.close()
            except Exception:
                pass
        _conn = _connect()
        _conn_born = time.time()
    return _conn


def run(sql, **params):
    """Виконує запит; при обриві з'єднання пробує ще раз з новим."""
    global _conn
    try:
        return _db().run(sql, **params)
    except (pg8000.native.InterfaceError, OSError):
        _conn = None
        return _db().run(sql, **params)


def columns():
    return [c["name"] for c in _db().columns or []]


def prepare():
    """Створює таблицю при першому виклику в контейнері Lambda."""
    global _prepared
    if _prepared:
        return
    with open(DDL_PATH, encoding="utf-8") as f:
        for statement in (s.strip() for s in f.read().split(";")):
            if statement:
                run(statement)
    _prepared = True


def _moment(value):
    if isinstance(value, datetime):
        return value
    moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)


def last_good_value(sensor_id, before):
    """Останній нормальний показ датчика за 5 хвилин до `before`."""
    rows = run(
        "SELECT value FROM readings "
        "WHERE sensor_id = :sid AND measured_at < :before "
        "AND measured_at >= :before - interval '5 minutes' "
        "AND status <> 'out_of_range' "
        "ORDER BY measured_at DESC LIMIT 1",
        sid=sensor_id, before=_moment(before),
    )
    return float(rows[0][0]) if rows else None


def save(rows):
    """Пакетна вставка; дублікати (той самий датчик і час) пропускаються."""
    if not rows:
        return 0
    groups, params = [], {}
    for n, row in enumerate(rows):
        groups.append("(" + ", ".join(f":{f}_{n}" for f in FIELDS) + ")")
        for f in FIELDS:
            value = row.get(f)
            if f == "measured_at":
                value = _moment(value)
            elif f in ("value", "raw_value", "delta", "lat", "lon") and value is not None:
                value = float(value)
            params[f"{f}_{n}"] = value
    inserted = run(
        f"INSERT INTO readings ({', '.join(FIELDS)}) VALUES {', '.join(groups)} "
        "ON CONFLICT (sensor_id, measured_at) DO NOTHING RETURNING sensor_id",
        **params,
    )
    return len(inserted)


def history(sensor_id, since, until, limit):
    rows = run(
        "SELECT sensor_id, sensor_type, value, unit, raw_value, raw_unit, delta, status, "
        "object_key, lat, lon, measured_at "
        "FROM readings WHERE sensor_id = :sid AND measured_at BETWEEN :since AND :until "
        "ORDER BY measured_at DESC LIMIT :lim",
        sid=sensor_id, since=_moment(since), until=_moment(until), lim=int(limit),
    )
    names = columns()
    result = []
    for values in rows:
        item = dict(zip(names, values))
        item["location"] = {"lat": item.pop("lat"), "lon": item.pop("lon")}
        moment = item["measured_at"].astimezone(timezone.utc)
        item["measured_at"] = moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"
        result.append(item)
    return result
