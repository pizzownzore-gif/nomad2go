#!/usr/bin/env python3
"""Tiny static server with HTTP Range support (PMTiles needs it).

Usage: server.py <port> <app_dir> <data_dir>
Serves app_dir at /, data_dir files under /data/, and a small pins API:
  GET    /api/pins        -> {"pins": [...]}
  POST   /api/pins        -> add one pin {name, category, lng, lat}
  DELETE /api/pins/<id>   -> remove one pin
Pins are stored in <data_dir>/pins.json so they survive app updates.
"""
import json
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse

PORT = int(sys.argv[1])
APP_DIR = os.path.abspath(sys.argv[2])
DATA_DIR = os.path.abspath(sys.argv[3])
PINS_FILE = os.path.join(DATA_DIR, "pins.json")
PINS_LOCK = threading.Lock()
CATEGORIES = {"water", "shelter", "rally", "home", "other"}

TYPES = {
    ".html": "text/html", ".js": "text/javascript", ".css": "text/css",
    ".json": "application/json", ".pbf": "application/x-protobuf",
    ".pmtiles": "application/octet-stream", ".png": "image/png",
}


def load_pins():
    try:
        with open(PINS_FILE) as f:
            pins = json.load(f)
        return pins if isinstance(pins, list) else []
    except (OSError, ValueError):
        return []


def save_pins(pins):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = PINS_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(pins, f)
    os.replace(tmp, PINS_FILE)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        path = unquote(urlparse(self.path).path)
        if path == "/api/pins":
            with PINS_LOCK:
                self.send_json(200, {"pins": load_pins()})
            return
        if path == "/":
            path = "/index.html"
        if path.startswith("/data/"):
            full = os.path.join(DATA_DIR, path[len("/data/"):])
            root = DATA_DIR
        else:
            full = os.path.join(APP_DIR, path.lstrip("/"))
            root = APP_DIR
        full = os.path.abspath(full)
        if not full.startswith(root) or not os.path.isfile(full):
            self.send_error(404)
            return
        size = os.path.getsize(full)
        start, end = 0, size - 1
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            spec = range_header[len("bytes="):].split(",")[0]
            lo, _, hi = spec.partition("-")
            if lo:
                start = int(lo)
                end = int(hi) if hi else size - 1
            elif hi:
                start = max(0, size - int(hi))
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        ext = os.path.splitext(full)[1]
        self.send_header("Content-Type", TYPES.get(ext, "application/octet-stream"))
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.end_headers()
        with open(full, "rb") as f:
            f.seek(start)
            remaining = end - start + 1
            while remaining > 0:
                chunk = f.read(min(65536, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def do_POST(self):
        path = unquote(urlparse(self.path).path)
        if path != "/api/pins":
            self.send_error(404)
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 8192:
                raise ValueError("bad length")
            data = json.loads(self.rfile.read(length))
            lng = float(data["lng"])
            lat = float(data["lat"])
            if not (-180 <= lng <= 180 and -90 <= lat <= 90):
                raise ValueError("bad coordinates")
            name = str(data.get("name") or "Pin").strip()[:80] or "Pin"
            category = str(data.get("category") or "other").lower()
            if category not in CATEGORIES:
                category = "other"
        except (ValueError, KeyError, TypeError):
            self.send_json(400, {"error": "invalid pin"})
            return
        pin = {
            "id": uuid.uuid4().hex[:12],
            "name": name,
            "category": category,
            "lng": lng,
            "lat": lat,
            "created": int(time.time()),
        }
        with PINS_LOCK:
            pins = load_pins()
            pins.append(pin)
            save_pins(pins)
        self.send_json(201, {"pin": pin})

    def do_DELETE(self):
        path = unquote(urlparse(self.path).path)
        if not path.startswith("/api/pins/"):
            self.send_error(404)
            return
        pin_id = path[len("/api/pins/"):]
        with PINS_LOCK:
            pins = load_pins()
            kept = [p for p in pins if p.get("id") != pin_id]
            if len(kept) == len(pins):
                self.send_json(404, {"error": "no such pin"})
                return
            save_pins(kept)
        self.send_json(200, {"deleted": pin_id})


HOST = sys.argv[4] if len(sys.argv) > 4 else "127.0.0.1"
ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
