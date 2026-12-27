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

Offline turn-by-turn routing (Valhalla):
  GET  /api/routing           -> packs, installed state, download state
  POST /api/routing/download  -> {id} download pack + engine. Local-only.
  POST /api/routing/delete    -> {id} remove pack. Local-only.
  POST /api/route             -> {from,to,costing} route via installed pack
Routing packs are prebuilt Valhalla tile tars (GitHub Release assets)
stored in <data_dir>/routing/. The engine is pyvalhalla (aarch64 wheel)
installed into <app_dir>/.venv by the recipe or on first pack download.
Remote shared-mode viewers may route; only local may download/delete.
"""
import glob
import gzip
import json
import math
import os
import sys
import subprocess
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


# ---- offline routing (Valhalla) ------------------------------------
ROUTING_DIR = os.path.join(DATA_DIR, "routing")
ROUTING_LOCK = threading.Lock()
ROUTING_PACKS = [
    {"id": "georgia", "name": "Georgia",
     "url": "https://github.com/pizzownzore-gif/nomad2go/releases/"
            "download/routing-v1/georgia-tiles.tar.gz",
     "size": "~220 MB download, ~585 MB on phone"},
]
PYVALHALLA_VERSION = "3.9.3"
ROUTE_DL = {"state": "idle", "pack": None, "downloaded": 0, "total": 0,
            "error": None}
_ACTORS = {}


def pack_path(pack_id):
    return os.path.join(ROUTING_DIR, pack_id + "-tiles.tar")


def engine_available():
    for pat in (os.path.join(APP_DIR, ".venv", "lib", "python*",
                             "site-packages"),
                os.path.join(APP_DIR, "pylibs")):
        for d in glob.glob(pat):
            if d not in sys.path:
                sys.path.insert(0, d)
    try:
        import valhalla  # noqa: F401
        return True
    except Exception:
        return False


def ensure_engine():
    """Install pyvalhalla into a venv under APP_DIR if missing."""
    if engine_available():
        return True
    venv = os.path.join(APP_DIR, ".venv")
    pip = os.path.join(venv, "bin", "pip")
    if not os.path.exists(pip):
        subprocess.run([sys.executable, "-m", "venv", venv],
                       check=True, timeout=300)
    subprocess.run([pip, "install", "--quiet",
                    "pyvalhalla==" + PYVALHALLA_VERSION],
                   check=True, timeout=900)
    return engine_available()


def routing_status(can_manage):
    packs = []
    for pack in ROUTING_PACKS:
        path = pack_path(pack["id"])
        installed = os.path.isfile(path)
        packs.append({
            "id": pack["id"], "name": pack["name"], "size": pack["size"],
            "installed": installed,
            "installedBytes": os.path.getsize(path) if installed else 0,
        })
    return {"packs": packs, "engine": engine_available(),
            "canManage": can_manage, "download": dict(ROUTE_DL)}


def download_pack(pack):
    try:
        ROUTE_DL.update(state="engine", pack=pack["id"], downloaded=0,
                        total=0, error=None)
        ensure_engine()
        ROUTE_DL.update(state="downloading")
        os.makedirs(ROUTING_DIR, exist_ok=True)
        tmp = pack_path(pack["id"]) + ".part"
        req = Request(pack["url"],
                      headers={"User-Agent": "nomad2go-routing"})
        done = 0
        with urlopen(req, timeout=120) as resp:
            ROUTE_DL["total"] = int(resp.headers.get("Content-Length") or 0)
            stream = gzip.GzipFile(fileobj=resp) \
                if pack["url"].endswith(".gz") else resp
            with open(tmp, "wb") as f:
                while True:
                    chunk = stream.read(262144)
                    if not chunk:
                        break
                    f.write(chunk)
                    done += len(chunk)
                    ROUTE_DL["downloaded"] = done
        os.replace(tmp, pack_path(pack["id"]))
        _ACTORS.pop(pack["id"], None)
        ROUTE_DL.update(state="done")
    except Exception as e:
        ROUTE_DL.update(state="error",
                        error="%s: %s" % (type(e).__name__, e))


def decode_polyline6(shape):
    coords, lat, lng, i = [], 0, 0, 0
    while i < len(shape):
        for is_lng in (False, True):
            shift = result = 0
            while True:
                b = ord(shape[i]) - 63
                i += 1
                result |= (b & 0x1f) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if result & 1 else result >> 1
            if is_lng:
                lng += delta
            else:
                lat += delta
        coords.append([lng / 1e6, lat / 1e6])
    return coords


def get_actor(pack_id):
    if pack_id not in _ACTORS:
        from valhalla import Actor, get_config
        os.makedirs(os.path.join(ROUTING_DIR, "tiles"), exist_ok=True)
        cfg = get_config(tile_extract=pack_path(pack_id),
                         tile_dir=os.path.join(ROUTING_DIR, "tiles"))
        _ACTORS[pack_id] = Actor(cfg)
    return _ACTORS[pack_id]


def compute_route(frm, to, costing):
    installed = [p for p in ROUTING_PACKS
                 if os.path.isfile(pack_path(p["id"]))]
    if not installed:
        return None, (409, {"error": "No routing pack installed — "
                            "download one in Routing.", "code": "no_pack"})
    if not engine_available():
        return None, (503, {"error": "Routing engine not installed — "
                            "download a routing pack to set it up.",
                            "code": "no_engine"})
    req = {"locations": [{"lat": frm["lat"], "lon": frm["lng"]},
                         {"lat": to["lat"], "lon": to["lng"]}],
           "costing": costing, "units": "kilometers",
           "directions_options": {"units": "kilometers"}}
    last_err = None
    for pack in installed:
        try:
            with ROUTING_LOCK:
                result = get_actor(pack["id"]).route(req)
            trip = result["trip"]
            leg = trip["legs"][0]
            return {
                "distanceKm": trip["summary"]["length"],
                "durationMin": round(trip["summary"]["time"] / 60, 1),
                "maneuvers": [{
                    "instruction": m.get("instruction", ""),
                    "distanceKm": m.get("length", 0),
                    "type": m.get("type"),
                } for m in leg.get("maneuvers", [])],
                "shape": decode_polyline6(leg["shape"]),
                "pack": pack["id"],
            }, None
        except Exception as e:
            last_err = e
    return None, (422, {"error": "No route found — the start or "
                        "destination may be outside the downloaded "
                        "routing pack area. (%s)" % last_err,
                        "code": "no_route"})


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
        if path == "/api/routing":
            local = self.client_address[0] in ("127.0.0.1", "::1")
            self.send_json(200, routing_status(local))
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
        if path in ("/api/route", "/api/routing/download",
                    "/api/routing/delete"):
            self.routing_post(path)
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

    def routing_post(self, path):
        local = self.client_address[0] in ("127.0.0.1", "::1")
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length <= 0 or length > 8192:
                raise ValueError("bad length")
            data = json.loads(self.rfile.read(length))
        except (ValueError, TypeError):
            self.send_json(400, {"error": "invalid request"})
            return
        if path == "/api/route":
            try:
                frm = {"lat": float(data["from"]["lat"]),
                       "lng": float(data["from"]["lng"])}
                to = {"lat": float(data["to"]["lat"]),
                      "lng": float(data["to"]["lng"])}
                for pt in (frm, to):
                    if not (-90 <= pt["lat"] <= 90 and
                            -180 <= pt["lng"] <= 180):
                        raise ValueError("bad coordinates")
                costing = str(data.get("costing") or "auto")
                if costing not in ("auto", "pedestrian", "bicycle"):
                    raise ValueError("bad costing")
            except (ValueError, KeyError, TypeError):
                self.send_json(400, {"error": "invalid route request"})
                return
            result, err = compute_route(frm, to, costing)
            if err:
                self.send_json(err[0], err[1])
            else:
                self.send_json(200, result)
            return
        # download/delete spend host storage/data — local-only.
        if not local:
            self.send_json(403, {"error": "routing pack management is "
                                 "local-only"})
            return
        pack = next((p for p in ROUTING_PACKS
                     if p["id"] == data.get("id")), None)
        if not pack:
            self.send_json(404, {"error": "no such routing pack"})
            return
        if path == "/api/routing/delete":
            _ACTORS.pop(pack["id"], None)
            try:
                os.remove(pack_path(pack["id"]))
            except OSError:
                pass
            self.send_json(200, routing_status(True))
            return
        if ROUTE_DL["state"] in ("engine", "downloading"):
            self.send_json(409, {"error": "download already running"})
            return
        threading.Thread(target=download_pack, args=(pack,),
                         daemon=True).start()
        self.send_json(202, routing_status(True))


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
