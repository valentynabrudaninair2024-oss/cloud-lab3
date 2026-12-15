import pytest

from rules import OK, OUT_OF_RANGE, SPIKE, BadReading, check_snapshot, normalize


def reading(sensor_type, value, unit, **extra):
    return {
        "sensor_id": "kyiv-test-1",
        "sensor_type": sensor_type,
        "value": value,
        "unit": unit,
        "location": {"lat": 50.45, "lon": 30.52},
        "measured_at": "2026-12-15T10:00:00.000Z",
        **extra,
    }


def test_fahrenheit_is_converted_to_celsius():
    result = normalize(reading("temperature", 212, "F"), previous=None)
    assert result == {"value": 100.0, "unit": "C", "delta": None, "status": OUT_OF_RANGE}


def test_kelvin_and_delta():
    result = normalize(reading("temperature", 295.15, "K"), previous=21.5)
    assert result["value"] == 22.0
    assert result["delta"] == 0.5
    assert result["status"] == OK


def test_jump_is_marked_as_anomaly():
    result = normalize(reading("humidity", 80, "%"), previous=50)
    assert result["status"] == SPIKE


def test_kilolux():
    result = normalize(reading("illuminance", 1.2, "klx"), previous=None)
    assert result["value"] == 1200
    assert result["unit"] == "lx"


@pytest.mark.parametrize("sensor_type,unit", [("humidity", "g/m3"), ("pressure", "hPa")])
def test_unknown_unit_or_type_is_rejected(sensor_type, unit):
    with pytest.raises(BadReading):
        normalize(reading(sensor_type, 1, unit), previous=None)


def camera(size, key="camera/kyiv-test-1/2026/12/15/a.jpg"):
    return reading("camera", size, "B", object_key=key)


def test_snapshot_matches_stored_file():
    result = check_snapshot(camera(2048), {"size": 2048, "content_type": "image/jpeg"})
    assert result["status"] == OK
    assert result["value"] == 2.0


def test_snapshot_size_mismatch():
    result = check_snapshot(camera(1000), {"size": 2048, "content_type": "image/jpeg"})
    assert result["status"] == SPIKE


def test_snapshot_wrong_type_or_too_big():
    assert check_snapshot(camera(10), {"size": 10, "content_type": "image/gif"})["status"] == OUT_OF_RANGE
    big = 2 * 1024 * 1024
    assert check_snapshot(camera(big), {"size": big, "content_type": "image/png"})["status"] == OUT_OF_RANGE


def test_snapshot_of_other_sensor_or_missing_file():
    with pytest.raises(BadReading):
        check_snapshot(camera(10, key="camera/other/x.jpg"), {"size": 10, "content_type": "image/jpeg"})
    with pytest.raises(BadReading):
        check_snapshot(camera(10), None)
