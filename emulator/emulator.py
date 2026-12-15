"""Емулятор IoT-датчиків: температура, вологість, освітленість і камера.

Налаштування — у devices.json, будь-яке з них можна перекрити змінними середовища
(API_URL, API_KEY, RUN_SECONDS, REPORT_EVERY, SPIKE_CHANCE).
"""
import asyncio
import io
import json
import logging
import math
import os
import random
import signal
from datetime import datetime, timezone

import aiohttp
from PIL import Image, ImageDraw

log = logging.getLogger("emulator")

# Поведінка числових датчиків: стартове значення, крок випадкового блукання,
# допустимі межі та значення, яке подається як навмисна аномалія.
PROFILES = {
    "temperature": {"unit": "C", "start": 19.5, "walk": 0.15, "min": -40, "max": 85, "spike": 140.0},
    "humidity": {"unit": "%", "start": 52.0, "walk": 0.4, "min": 0, "max": 100, "spike": 130.0},
    "illuminance": {"unit": "lx", "start": 450.0, "walk": 12.0, "min": 0, "max": 100000, "spike": -25.0},
}
SNAPSHOT_LIMIT = 1024 * 1024
FRAME = (800, 600)


def utc_now():
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def read_settings():
    here = os.path.dirname(os.path.abspath(__file__))
    with open(os.environ.get("DEVICES_FILE", os.path.join(here, "devices.json")), encoding="utf-8") as f:
        cfg = json.load(f)
    for key in ("api_url", "api_key", "run_seconds", "report_every", "spike_chance"):
        cfg[key] = os.environ.get(key.upper(), cfg[key])
    cfg["api_url"] = cfg["api_url"].rstrip("/")
    for dev in cfg["devices"]:
        if dev["type"] == "camera":
            if not 10 <= float(dev["every_s"]) <= 30:
                raise SystemExit(f"{dev['id']}: camera every_s must be 10..30")
        elif not 20 <= int(dev["every_ms"]) <= 100:
            raise SystemExit(f"{dev['id']}: every_ms must be 20..100")
    return cfg


class Device:
    def __init__(self, dev):
        self.id = dev["id"]
        self.type = dev["type"]
        self.location = dev["location"]
        self.ok = 0
        self.failed = 0
        self.last_error = None

    def fail(self, error):
        self.failed += 1
        self.last_error = error


class NumericSensor(Device):
    def __init__(self, dev):
        super().__init__(dev)
        self.pause = int(dev["every_ms"]) / 1000
        self.profile = PROFILES[self.type]
        self.level = self.profile["start"]

    def reading(self, spike_chance):
        p = self.profile
        if random.random() < spike_chance:
            value = p["spike"]
        else:
            self.level = min(p["max"], max(p["min"], self.level + random.gauss(0, p["walk"])))
            value = round(self.level, 2)
        return {
            "sensor_id": self.id,
            "sensor_type": self.type,
            "value": value,
            "unit": p["unit"],
            "location": self.location,
            "measured_at": utc_now(),
        }


class Camera(Device):
    def __init__(self, dev):
        super().__init__(dev)
        self.pause = float(dev["every_s"])
        self.frame_no = 0
        self.bytes_sent = 0

    def picture(self, stamp):
        """Синтетичний «кадр»: шум, рухоме сонце і підпис з часом."""
        self.frame_no += 1
        w, h = FRAME
        base = Image.merge("RGB", (
            Image.effect_noise(FRAME, 30),
            Image.linear_gradient("L").rotate(90).resize(FRAME),
            Image.effect_noise(FRAME, 60),
        ))
        draw = ImageDraw.Draw(base)
        angle = self.frame_no / 10
        cx, cy = w / 2 + math.cos(angle) * 250, h / 2 - math.sin(angle) * 150
        draw.ellipse((cx - 50, cy - 50, cx + 50, cy + 50), fill=(255, 210, 60))
        draw.rectangle((0, h - 30, w, h), fill=(20, 20, 20))
        draw.text((10, h - 22), f"{self.id} #{self.frame_no} {stamp}", fill=(230, 230, 230))
        for quality in (85, 70, 55, 40):
            out = io.BytesIO()
            base.save(out, "JPEG", quality=quality)
            if out.tell() <= SNAPSHOT_LIMIT:
                return out.getvalue()
        raise RuntimeError("frame is larger than 1 MB")


async def post_reading(http, cfg, device, body):
    try:
        async with http.post(f"{cfg['api_url']}/readings", json=body, headers={"x-api-key": cfg["api_key"]}) as r:
            if r.status < 300:
                device.ok += 1
                return
            device.fail(f"HTTP {r.status}: {(await r.text())[:200]}")
    except (aiohttp.ClientError, asyncio.TimeoutError) as exc:
        device.fail(repr(exc))


async def run_numeric(http, cfg, sensor, stop):
    pending = set()
    while not stop.is_set():
        task = asyncio.create_task(post_reading(http, cfg, sensor, sensor.reading(float(cfg["spike_chance"]))))
        pending.add(task)
        task.add_done_callback(pending.discard)
        await asyncio.sleep(sensor.pause)
    if pending:
        await asyncio.gather(*pending)


async def take_snapshot(http, cfg, cam):
    headers = {"x-api-key": cfg["api_key"]}
    stamp = utc_now()
    jpeg = await asyncio.get_running_loop().run_in_executor(None, cam.picture, stamp)
    try:
        ask = {"sensor_id": cam.id, "content_type": "image/jpeg", "content_length": len(jpeg)}
        async with http.post(f"{cfg['api_url']}/uploads", json=ask, headers=headers) as r:
            if r.status != 201:
                raise RuntimeError(f"uploads: HTTP {r.status}: {await r.text()}")
            ticket = await r.json()
        async with http.put(ticket["upload_url"], data=jpeg, headers={"Content-Type": "image/jpeg"},
                            timeout=aiohttp.ClientTimeout(total=30)) as r:
            if r.status != 200:
                raise RuntimeError(f"s3 put: HTTP {r.status}: {(await r.text())[:200]}")
        cam.bytes_sent += len(jpeg)
        body = {
            "sensor_id": cam.id,
            "sensor_type": "camera",
            "value": len(jpeg),
            "unit": "B",
            "location": cam.location,
            "measured_at": stamp,
            "object_key": ticket["object_key"],
        }
        async with http.post(f"{cfg['api_url']}/readings", json=body, headers=headers) as r:
            if r.status >= 300:
                raise RuntimeError(f"readings: HTTP {r.status}: {await r.text()}")
        cam.ok += 1
    except (aiohttp.ClientError, asyncio.TimeoutError, RuntimeError, KeyError) as exc:
        cam.fail(repr(exc))


async def run_camera(http, cfg, cam, stop):
    while not stop.is_set():
        await take_snapshot(http, cfg, cam)
        try:
            await asyncio.wait_for(stop.wait(), cam.pause)
        except asyncio.TimeoutError:
            pass


def print_summary(devices, title):
    for d in devices:
        extra = f" kb={d.bytes_sent // 1024}" if isinstance(d, Camera) else ""
        log.info("%-14s ok=%-6d failed=%d%s", d.id, d.ok, d.failed, extra)
        if d.last_error:
            log.warning("%s: %s", d.id, d.last_error)
            d.last_error = None
    log.info("%s ok=%d failed=%d", title, sum(d.ok for d in devices), sum(d.failed for d in devices))


async def reporter(devices, every):
    while True:
        await asyncio.sleep(every)
        print_summary(devices, "so far")


async def main():
    cfg = read_settings()
    devices = [Camera(d) if d["type"] == "camera" else NumericSensor(d) for d in cfg["devices"]]
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass  # Windows: зупинка по Ctrl+C або за RUN_SECONDS
    if float(cfg["run_seconds"]) > 0:
        loop.call_later(float(cfg["run_seconds"]), stop.set)

    log.info("target %s, running %s s", cfg["api_url"], cfg["run_seconds"])
    report_task = asyncio.create_task(reporter(devices, float(cfg["report_every"])))
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5)) as http:
        await asyncio.gather(*(
            run_camera(http, cfg, d, stop) if isinstance(d, Camera) else run_numeric(http, cfg, d, stop)
            for d in devices
        ))
    report_task.cancel()
    print_summary(devices, "TOTAL")


if __name__ == "__main__":
    logging.basicConfig(level="INFO", format="%(asctime)s %(levelname)s %(message)s")
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        pass
