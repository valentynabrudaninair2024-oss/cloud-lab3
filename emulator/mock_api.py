"""Локальна заглушка API для перевірки емулятора без AWS.

Перевіряє тіло запитів тими самими JSON-схемами, що й API Gateway,
і імітує видачу посилання та завантаження знімка в «бакет» у пам'яті.
"""
import json
import os
import uuid
from collections import Counter
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from jsonschema import Draft4Validator

SCHEMAS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "schema")
KEY = os.environ.get("API_KEY", "local-key")
PORT = int(os.environ.get("PORT", "8080"))


def validator(name):
    with open(os.path.join(SCHEMAS, name), encoding="utf-8") as f:
        return Draft4Validator(json.load(f))


READING = validator("reading.json")
UPLOAD = validator("upload_request.json")
stored = {}
waiting = {}
counts = Counter()


class MockApi(BaseHTTPRequestHandler):
    def send_json(self, status, payload, what):
        counts[f"{what}:{status}"] += 1
        if what != "reading" or sum(counts.values()) % 500 == 0:
            print(dict(counts), flush=True)
        data = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def raw_body(self):
        return self.rfile.read(int(self.headers.get("Content-Length", 0)))

    def checked_body(self, schema, what):
        if self.headers.get("x-api-key") != KEY:
            self.send_json(403, {"message": "Forbidden"}, what)
            return None
        try:
            body = json.loads(self.raw_body())
        except ValueError:
            self.send_json(400, {"message": "Invalid JSON"}, what)
            return None
        problems = [f"{'/'.join(map(str, e.path)) or '(root)'}: {e.message}" for e in schema.iter_errors(body)]
        if problems:
            self.send_json(400, {"message": "Invalid request body", "details": problems}, what)
            return None
        return body

    def do_POST(self):
        if self.path.rstrip("/") == "/uploads":
            body = self.checked_body(UPLOAD, "upload")
            if body is None:
                return
            key = f"camera/{body['sensor_id']}/{uuid.uuid4().hex[:12]}.jpg"
            waiting[key] = (body["content_type"], body["content_length"])
            return self.send_json(201, {
                "object_key": key,
                "upload_url": f"http://{self.headers['Host']}/s3/{key}",
                "method": "PUT",
                "expires_in": 60,
            }, "upload")

        if self.path.rstrip("/") != "/readings":
            return self.send_json(404, {"message": "Not found"}, "other")
        body = self.checked_body(READING, "reading")
        if body is None:
            return
        if body["sensor_type"] == "camera" and body["object_key"] not in stored:
            return self.send_json(400, {"message": "snapshot was not uploaded"}, "camera")
        self.send_json(202, {"accepted": True, "message_id": str(uuid.uuid4())},
                       "camera" if body["sensor_type"] == "camera" else "reading")

    def do_PUT(self):
        key = self.path.removeprefix("/s3/")
        expected = waiting.pop(key, None)
        data = self.raw_body()
        if expected is None or expected != (self.headers.get("Content-Type"), len(data)):
            return self.send_json(403, {"message": "SignatureDoesNotMatch"}, "s3")
        stored[key] = data
        counts["s3:200"] += 1
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()

    def log_message(self, *args):
        pass


if __name__ == "__main__":
    print(f"mock API on http://localhost:{PORT}  (POST /readings, POST /uploads)", flush=True)
    ThreadingHTTPServer(("0.0.0.0", PORT), MockApi).serve_forever()
