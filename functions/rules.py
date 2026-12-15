"""Правила перевірки та нормалізації показів датчиків.

Модуль не залежить від AWS, тому його легко покрити тестами локально.
"""
from dataclasses import dataclass, field
from typing import Callable, Dict, Optional

OK = "ok"
SPIKE = "anomaly"
OUT_OF_RANGE = "out_of_range"

MAX_SNAPSHOT_BYTES = 1024 * 1024
SNAPSHOT_TYPES = {"image/jpeg": "jpg", "image/png": "png"}


class BadReading(ValueError):
    """Показ, який неможливо обробити (буде повернений у чергу)."""


@dataclass(frozen=True)
class SensorRule:
    base_unit: str
    lower: float
    upper: float
    max_step: float
    to_base: Dict[str, Callable[[float], float]] = field(default_factory=dict)


RULES = {
    "temperature": SensorRule(
        base_unit="C", lower=-40, upper=85, max_step=5,
        to_base={
            "C": lambda v: v,
            "F": lambda v: (v - 32) * 5 / 9,
            "K": lambda v: v - 273.15,
        },
    ),
    "humidity": SensorRule(
        base_unit="%", lower=0, upper=100, max_step=10,
        to_base={"%": lambda v: v},
    ),
    "illuminance": SensorRule(
        base_unit="lx", lower=0, upper=100_000, max_step=2000,
        to_base={"lx": lambda v: v, "klx": lambda v: v * 1000},
    ),
}


def snapshot_prefix(sensor_id: str) -> str:
    return f"camera/{sensor_id}/"


def to_base_unit(rule: SensorRule, reading: dict) -> float:
    unit = reading.get("unit")
    convert = rule.to_base.get(unit)
    if convert is None:
        raise BadReading(f"unit {unit!r} is not supported for {reading.get('sensor_type')}")
    return round(convert(float(reading["value"])), 3)


def status_for(value: float, delta: Optional[float], rule: SensorRule) -> str:
    if value < rule.lower or value > rule.upper:
        return OUT_OF_RANGE
    if delta is not None and abs(delta) > rule.max_step:
        return SPIKE
    return OK


def normalize(reading: dict, previous: Optional[float]) -> dict:
    """Переводить числовий показ у базову одиницю і визначає його статус."""
    rule = RULES.get(reading.get("sensor_type"))
    if rule is None:
        raise BadReading(f"sensor_type {reading.get('sensor_type')!r} is unknown")
    value = to_base_unit(rule, reading)
    delta = None if previous is None else round(value - previous, 3)
    return {
        "value": value,
        "unit": rule.base_unit,
        "delta": delta,
        "status": status_for(value, delta, rule),
    }


def check_snapshot(reading: dict, stored: Optional[dict]) -> dict:
    """Звіряє повідомлення камери з файлом, який реально лежить у S3.

    stored — {"size": int, "content_type": str} або None, якщо файла немає.
    """
    key = reading.get("object_key")
    if not isinstance(key, str) or not key.startswith(snapshot_prefix(reading["sensor_id"])):
        raise BadReading(f"object_key {key!r} does not belong to {reading['sensor_id']}")
    if stored is None:
        raise BadReading(f"snapshot {key} was not uploaded")

    unit = reading.get("unit")
    if unit == "B":
        declared = int(reading["value"])
    elif unit == "kB":
        declared = int(round(float(reading["value"]) * 1024))
    else:
        raise BadReading(f"unit {unit!r} is not supported for camera")

    if stored["size"] > MAX_SNAPSHOT_BYTES or stored["content_type"] not in SNAPSHOT_TYPES:
        status = OUT_OF_RANGE
    elif stored["size"] != declared:
        status = SPIKE
    else:
        status = OK
    return {
        "value": round(stored["size"] / 1024, 3),
        "unit": "kB",
        "delta": None,
        "status": status,
        "object_key": key,
    }
