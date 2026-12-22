#!/usr/bin/env python3
"""Tiny static server with HTTP Range support (PMTiles needs it).

Usage: server.py <port> <app_dir> <data_dir>
Serves app_dir at /, data_dir files under /data/, and a small pins API:
  GET    /api/pins        -> {"pins": [...]}
  POST   /api/pins        -> add one pin {name, category, lng, lat}
  DELETE /api/pins/<id>   -> remove one pin
Pins are stored in <data_dir>/pins.json so they survive app updates.

Meshtastic public node pins:
  GET  /api/mesh          -> cached nodes + fetchedAt (works offline)
  POST /api/mesh/refresh  -> {lat, lng, radiusKm?} fetch public map,
                             filter to radius, cache. Local-only.
Node data: Meshtastic public map (meshtastic.liamcottle.net), nodes
heard via MQTT. Cached in <data_dir>/mesh-nodes.json.
"""
import gzip
import json
import math
import os
import sys
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import unquote, urlparse
from urllib.request import Request, urlopen

PORT = int(sys.argv[1])
APP_DIR = os.path.abspath(sys.argv[2])
DATA_DIR = os.path.abspath(sys.argv[3])
PINS_FILE = os.path.join(DATA_DIR, "pins.json")
PINS_LOCK = threading.Lock()
CATEGORIES = {"water", "shelter", "rally", "home", "other"}
MESH_FILE = os.path.join(DATA_DIR, "mesh-nodes.json")
MESH_LOCK = threading.Lock()
MESH_API = os.environ.get("MESH_API_URL", "https://meshtastic.liamcottle.net/api/v1/nodes")
MESH_SOURCE = "Meshtastic public map (meshtastic.liamcottle.net)"
MESH_MAX_NODES = 500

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


def load_mesh():
    try:
        with open(MESH_FILE) as f:
            data = json.load(f)
        if isinstance(data, dict) and isinstance(data.get("nodes"), list):
            return data
    except (OSError, ValueError):
        pass
    return {"nodes": [], "fetchedAt": None, "center": None, "radiusKm": None,
            "source": MESH_SOURCE}


def save_mesh(data):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = MESH_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, MESH_FILE)


def haversine_km(lat1, lng1, lat2, lng2):
    p = math.radians
    h = (math.sin(p(lat2 - lat1) / 2) ** 2 +
         math.cos(p(lat1)) * math.cos(p(lat2)) * math.sin(p(lng2 - lng1) / 2) ** 2)
    return 2 * 6371 * math.asin(math.sqrt(h))


def fetch_mesh(lat, lng, radius_km):
    """Fetch the public Meshtastic node list, keep nodes near (lat, lng).

    The API has no bbox filter and returns every node worldwide
    (~20 MB JSON, ~2.4 MB gzipped), so ask for gzip and filter here.
    """
    req = Request(MESH_API, headers={
        "User-Agent": "N.O.M.A.D. 2 Go (offline maps mesh pins)",
        "Accept-Encoding": "gzip",
    })
    with urlopen(req, timeout=60) as resp:
        raw = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            raw = gzip.decompress(raw)
    nodes = json.loads(raw).get("nodes") or []
    kept = []
    for n in nodes:
        nlat, nlng = n.get("latitude"), n.get("longitude")
        if not nlat or not nlng:
            continue
        # API coordinates are degrees * 1e7 (Meshtastic convention).
        nlat, nlng = nlat / 1e7, nlng / 1e7
        if not (-90 <= nlat <= 90 and -180 <= nlng <= 180):
            continue
        dist = haversine_km(lat, lng, nlat, nlng)
        if dist > radius_km:
            continue
        kept.append({
            "id": n.get("node_id_hex") or str(n.get("node_id") or ""),
            "name": str(n.get("long_name") or "Meshtastic node")[:80],
            "shortName": str(n.get("short_name") or "")[:16],
            "lat": nlat, "lng": nlng,
            "hardware": n.get("hardware_model_name"),
            "role": n.get("role_name"),
            "lastHeard": n.get("updated_at"),
            "distanceKm": round(dist, 1),
        })
    kept.sort(key=lambda n: n["distanceKm"])
    return kept[:MESH_MAX_NODES]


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
        if path == "/api/mesh":
            with MESH_LOCK:
                self.send_json(200, load_mesh())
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
        if path == "/api/mesh/refresh":
            self.refresh_mesh()
            return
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

    def refresh_mesh(self):
        # Refresh spends the host phone's data — local-only, like the
        # guides manuals download. Remote viewers get the cache.
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            self.send_json(403, {"error": "refresh is local-only"})
            return
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 8192:
                raise ValueError("bad length")
            data = json.loads(self.rfile.read(length))
            lat = float(data["lat"])
            lng = float(data["lng"])
            if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                raise ValueError("bad coordinates")
            radius = float(data.get("radiusKm") or 150)
            radius = max(10.0, min(500.0, radius))
        except (ValueError, KeyError, TypeError):
            self.send_json(400, {"error": "invalid refresh request"})
            return
        try:
            nodes = fetch_mesh(lat, lng, radius)
        except Exception as e:
            # Offline or API down: serve the cache, never wipe it.
            with MESH_LOCK:
                cached = load_mesh()
            cached["error"] = "refresh failed (%s) — showing cached nodes" % type(e).__name__
            self.send_json(200, cached)
            return
        result = {"nodes": nodes, "fetchedAt": int(time.time()),
                  "center": {"lat": lat, "lng": lng}, "radiusKm": radius,
                  "source": MESH_SOURCE}
        with MESH_LOCK:
            save_mesh(result)
        self.send_json(200, result)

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
