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
Routing packs are built on the phone: the state OSM extract is
downloaded from Geofabrik, Valhalla tiles are built locally, and
only the tile tar stays in <data_dir>/routing/. The engine is pyvalhalla (aarch64 wheel)
installed into <app_dir>/.venv by the recipe or on first pack download.
Remote shared-mode viewers may route; only local may download/delete.

Address/place search:
  GET /api/geocode?q=&lat=&lng= -> Nominatim results, cached on disk
Search only runs on an explicit user search, and the query is sent to
OpenStreetMap's Nominatim service (that's how online geocoding works).
Remote shared-mode users may search too — it's their own query, same
as routing. Successful searches are cached in
<data_dir>/geocode-cache.json so repeats work offline.
"""
import glob
import gzip
import shutil
import json
import math
import os
import sys
import subprocess
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse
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
GEOCODE_FILE = os.path.join(DATA_DIR, "geocode-cache.json")
GEOCODE_LOCK = threading.Lock()
NOMINATIM_URL = os.environ.get(
    "NOMINATIM_URL", "https://nominatim.openstreetmap.org/search")
GEOCODE_MAX_ENTRIES = 500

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


# ---- address search (Nominatim + on-disk cache) --------------------
def _geocode_key(q):
    return " ".join(q.lower().split())


def load_geocode_cache():
    try:
        with open(GEOCODE_FILE) as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def save_geocode_cache(cache):
    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = GEOCODE_FILE + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cache, f)
    os.replace(tmp, GEOCODE_FILE)


def geocode(q, lat=None, lng=None):
    """Return (results, cached). Raises on network/service failure.

    Cache-first: a repeat search never touches the network, so it
    works offline. Only an explicit user search reaches Nominatim.
    """
    key = _geocode_key(q)
    with GEOCODE_LOCK:
        entry = load_geocode_cache().get(key)
    if entry and isinstance(entry.get("results"), list):
        return entry["results"], True
    params = "q=%s&format=jsonv2&limit=5&addressdetails=1" % quote(q)
    if lat is not None and lng is not None:
        # Bias (not restrict) toward the current map view.
        params += "&viewbox=%.4f,%.4f,%.4f,%.4f&bounded=0" % (
            lng - 0.5, lat + 0.5, lng + 0.5, lat - 0.5)
    req = Request(NOMINATIM_URL + "?" + params, headers={
        # Nominatim usage policy: identify the app, no bulk use.
        "User-Agent": "N.O.M.A.D. 2 Go offline maps "
                      "(github.com/pizzownzore-gif/nomad2go)",
        "Accept-Language": "en",
    })
    with urlopen(req, timeout=15) as resp:
        raw = json.loads(resp.read())
    results = []
    for r in raw if isinstance(raw, list) else []:
        try:
            rlat, rlng = float(r["lat"]), float(r["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        if not (-90 <= rlat <= 90 and -180 <= rlng <= 180):
            continue
        results.append({
            "name": str(r.get("display_name") or r.get("name") or "")[:200],
            "lat": rlat, "lng": rlng,
            "type": r.get("type"), "class": r.get("class") or r.get("category"),
        })
    with GEOCODE_LOCK:
        cache = load_geocode_cache()
        cache[key] = {"query": q, "results": results,
                      "cachedAt": int(time.time())}
        if len(cache) > GEOCODE_MAX_ENTRIES:
            oldest = sorted(cache.items(),
                            key=lambda kv: kv[1].get("cachedAt", 0))
            for old_key, _ in oldest[:len(cache) - GEOCODE_MAX_ENTRIES]:
                del cache[old_key]
        save_geocode_cache(cache)
    return results, False


# ---- offline routing (Valhalla) ------------------------------------
ROUTING_DIR = os.path.join(DATA_DIR, "routing")
ROUTING_LOCK = threading.Lock()
ROUTING_PACKS = [
    {"id": "alabama", "name": "Alabama",
     "url": "https://download.geofabrik.de/north-america/us/alabama-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "alaska", "name": "Alaska",
     "url": "https://download.geofabrik.de/north-america/us/alaska-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "arizona", "name": "Arizona",
     "url": "https://download.geofabrik.de/north-america/us/arizona-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "arkansas", "name": "Arkansas",
     "url": "https://download.geofabrik.de/north-america/us/arkansas-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "california", "name": "California",
     "url": "https://download.geofabrik.de/north-america/us/california-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "colorado", "name": "Colorado",
     "url": "https://download.geofabrik.de/north-america/us/colorado-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "connecticut", "name": "Connecticut",
     "url": "https://download.geofabrik.de/north-america/us/connecticut-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "delaware", "name": "Delaware",
     "url": "https://download.geofabrik.de/north-america/us/delaware-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "district-of-columbia", "name": "District of Columbia",
     "url": "https://download.geofabrik.de/north-america/us/district-of-columbia-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "florida", "name": "Florida",
     "url": "https://download.geofabrik.de/north-america/us/florida-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "georgia", "name": "Georgia",
     "url": "https://download.geofabrik.de/north-america/us/georgia-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "hawaii", "name": "Hawaii",
     "url": "https://download.geofabrik.de/north-america/us/hawaii-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "idaho", "name": "Idaho",
     "url": "https://download.geofabrik.de/north-america/us/idaho-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "illinois", "name": "Illinois",
     "url": "https://download.geofabrik.de/north-america/us/illinois-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "indiana", "name": "Indiana",
     "url": "https://download.geofabrik.de/north-america/us/indiana-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "iowa", "name": "Iowa",
     "url": "https://download.geofabrik.de/north-america/us/iowa-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "kansas", "name": "Kansas",
     "url": "https://download.geofabrik.de/north-america/us/kansas-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "kentucky", "name": "Kentucky",
     "url": "https://download.geofabrik.de/north-america/us/kentucky-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "louisiana", "name": "Louisiana",
     "url": "https://download.geofabrik.de/north-america/us/louisiana-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "maine", "name": "Maine",
     "url": "https://download.geofabrik.de/north-america/us/maine-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "maryland", "name": "Maryland",
     "url": "https://download.geofabrik.de/north-america/us/maryland-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "massachusetts", "name": "Massachusetts",
     "url": "https://download.geofabrik.de/north-america/us/massachusetts-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "michigan", "name": "Michigan",
     "url": "https://download.geofabrik.de/north-america/us/michigan-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "minnesota", "name": "Minnesota",
     "url": "https://download.geofabrik.de/north-america/us/minnesota-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "mississippi", "name": "Mississippi",
     "url": "https://download.geofabrik.de/north-america/us/mississippi-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "missouri", "name": "Missouri",
     "url": "https://download.geofabrik.de/north-america/us/missouri-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "montana", "name": "Montana",
     "url": "https://download.geofabrik.de/north-america/us/montana-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "nebraska", "name": "Nebraska",
     "url": "https://download.geofabrik.de/north-america/us/nebraska-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "nevada", "name": "Nevada",
     "url": "https://download.geofabrik.de/north-america/us/nevada-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "new-hampshire", "name": "New Hampshire",
     "url": "https://download.geofabrik.de/north-america/us/new-hampshire-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "new-jersey", "name": "New Jersey",
     "url": "https://download.geofabrik.de/north-america/us/new-jersey-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "new-mexico", "name": "New Mexico",
     "url": "https://download.geofabrik.de/north-america/us/new-mexico-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "new-york", "name": "New York",
     "url": "https://download.geofabrik.de/north-america/us/new-york-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "north-carolina", "name": "North Carolina",
     "url": "https://download.geofabrik.de/north-america/us/north-carolina-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "north-dakota", "name": "North Dakota",
     "url": "https://download.geofabrik.de/north-america/us/north-dakota-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "ohio", "name": "Ohio",
     "url": "https://download.geofabrik.de/north-america/us/ohio-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "oklahoma", "name": "Oklahoma",
     "url": "https://download.geofabrik.de/north-america/us/oklahoma-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "oregon", "name": "Oregon",
     "url": "https://download.geofabrik.de/north-america/us/oregon-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "pennsylvania", "name": "Pennsylvania",
     "url": "https://download.geofabrik.de/north-america/us/pennsylvania-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "rhode-island", "name": "Rhode Island",
     "url": "https://download.geofabrik.de/north-america/us/rhode-island-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "south-carolina", "name": "South Carolina",
     "url": "https://download.geofabrik.de/north-america/us/south-carolina-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "south-dakota", "name": "South Dakota",
     "url": "https://download.geofabrik.de/north-america/us/south-dakota-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "tennessee", "name": "Tennessee",
     "url": "https://download.geofabrik.de/north-america/us/tennessee-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "texas", "name": "Texas",
     "url": "https://download.geofabrik.de/north-america/us/texas-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "utah", "name": "Utah",
     "url": "https://download.geofabrik.de/north-america/us/utah-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "vermont", "name": "Vermont",
     "url": "https://download.geofabrik.de/north-america/us/vermont-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "virginia", "name": "Virginia",
     "url": "https://download.geofabrik.de/north-america/us/virginia-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "washington", "name": "Washington",
     "url": "https://download.geofabrik.de/north-america/us/washington-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "west-virginia", "name": "West Virginia",
     "url": "https://download.geofabrik.de/north-america/us/west-virginia-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "wisconsin", "name": "Wisconsin",
     "url": "https://download.geofabrik.de/north-america/us/wisconsin-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "wyoming", "name": "Wyoming",
     "url": "https://download.geofabrik.de/north-america/us/wyoming-latest.osm.pbf",
     "kind": "state", "size": "state map download + on-phone build (Wi-Fi, ~10 min)"},
    {"id": "us-northeast", "name": "Northeast region", "kind": "region",
     "url": "https://download.geofabrik.de/north-america/us-northeast/us-northeast-latest.osm.pbf",
     "size": "~1.8 GB download, multi-GB build — Wi-Fi + plugged in, likely 1+ hour",
     "warning": "Region pack: ~1.8 GB download and a long on-phone build (likely 1+ hour, several GB free space needed). Wi-Fi and charger strongly recommended."},
    {"id": "us-south", "name": "South region", "kind": "region",
     "url": "https://download.geofabrik.de/north-america/us-south/us-south-latest.osm.pbf",
     "size": "~4.2 GB download, multi-GB build — Wi-Fi + plugged in, likely hours",
     "warning": "Region pack: ~4.2 GB download and a very long on-phone build (likely hours, 15+ GB free space needed). Wi-Fi and charger strongly recommended; may fail on low-RAM phones."},
    {"id": "us-midwest", "name": "Midwest region", "kind": "region",
     "url": "https://download.geofabrik.de/north-america/us-midwest/us-midwest-latest.osm.pbf",
     "size": "~2.6 GB download, multi-GB build — Wi-Fi + plugged in, likely 1+ hour",
     "warning": "Region pack: ~2.6 GB download and a long on-phone build (likely 1+ hour, 10+ GB free space needed). Wi-Fi and charger strongly recommended."},
    {"id": "us-west", "name": "West region", "kind": "region",
     "url": "https://download.geofabrik.de/north-america/us-west/us-west-latest.osm.pbf",
     "size": "~3.5 GB download, multi-GB build — Wi-Fi + plugged in, likely hours",
     "warning": "Region pack: ~3.5 GB download and a very long on-phone build (likely hours, 12+ GB free space needed). Wi-Fi and charger strongly recommended; may fail on low-RAM phones."},
    {"id": "us-pacific", "name": "Pacific region (AK/HI/territories)", "kind": "region",
     "url": "https://download.geofabrik.de/north-america/us-pacific/us-pacific-latest.osm.pbf",
     "size": "~0.2 GB download + on-phone build (Wi-Fi, ~10 min)",
     "warning": "Region pack: ~0.2 GB download. Wi-Fi recommended."},
    {"id": "entire-us", "name": "Entire US", "kind": "us",
     "url": "https://download.geofabrik.de/north-america/us/us-latest.osm.pbf",
     "size": "~12.4 GB download, huge build — likely impractical on most phones",
     "warning": "ENTIRE US: ~12.4 GB download, then a tile build that will likely take many hours, need 40+ GB free space, and may fail or run out of memory on most phones. A state or region pack is strongly recommended instead. Continue only on Wi-Fi, plugged in, with lots of free storage."},
]
PYVALHALLA_VERSION = "3.9.3"
ROUTE_DL = {"state": "idle", "pack": None, "packName": None,
            "downloaded": 0, "total": 0, "error": None, "startedAt": None}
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


def _tail(text, limit=1200):
    text = (text or "").strip()
    return text[-limit:] if len(text) > limit else text


def run_checked(cmd, stage, timeout):
    """Run a subprocess, raising with its stderr tail on failure so the
    UI can show the real reason instead of a bare exit code."""
    try:
        proc = subprocess.run(cmd, timeout=timeout, stdout=subprocess.PIPE,
                              stderr=subprocess.STDOUT, text=True,
                              errors="replace")
    except FileNotFoundError as e:
        raise RuntimeError("%s: command not found: %s" % (stage, e.filename))
    except subprocess.TimeoutExpired:
        raise RuntimeError("%s: timed out after %ds" % (stage, timeout))
    if proc.returncode != 0:
        raise RuntimeError("%s failed (exit %d): %s" %
                           (stage, proc.returncode,
                            _tail(proc.stdout) or "no output"))
    return proc.stdout


def ensure_engine():
    """Install pyvalhalla into a venv under APP_DIR if missing.

    Tries, in order: existing venv, fresh venv, apt python3-venv then
    venv, pip --target into APP_DIR/pylibs. Every failure is collected
    and raised together so the phone shows why setup failed."""
    if engine_available():
        return True
    errors = []
    venv = os.path.join(APP_DIR, ".venv")
    pip = os.path.join(venv, "bin", "pip")

    def try_venv():
        if not os.path.exists(pip):
            run_checked([sys.executable, "-m", "venv", venv],
                        "create Python venv", 300)
        run_checked([pip, "install", "--quiet", "--disable-pip-version-check",
                     "pyvalhalla==" + PYVALHALLA_VERSION],
                    "pip install pyvalhalla", 900)
        return engine_available()

    try:
        if try_venv():
            return True
        errors.append("venv install finished but valhalla still not importable")
    except Exception as e:
        errors.append(str(e))
    # python3-venv / ensurepip missing is common in minimal Debian.
    try:
        run_checked(["apt-get", "update", "-qq"], "apt-get update", 600)
        run_checked(["apt-get", "install", "-y", "-qq", "python3-venv",
                     "python3-pip"], "apt-get install python3-venv", 600)
        shutil.rmtree(venv, ignore_errors=True)
        if try_venv():
            return True
        errors.append("venv retry after apt finished but valhalla not importable")
    except Exception as e:
        errors.append(str(e))
    # Last resort: pip --target (engine_available checks APP_DIR/pylibs).
    try:
        pylibs = os.path.join(APP_DIR, "pylibs")
        os.makedirs(pylibs, exist_ok=True)
        run_checked([sys.executable, "-m", "pip", "install", "--quiet",
                     "--disable-pip-version-check", "--target", pylibs,
                     "pyvalhalla==" + PYVALHALLA_VERSION],
                    "pip install --target pylibs", 900)
        if engine_available():
            return True
        errors.append("pip --target finished but valhalla still not importable")
    except Exception as e:
        errors.append(str(e))
    raise RuntimeError("Routing engine setup failed. " +
                       " | ".join(errors))


def routing_status(can_manage):
    packs = []
    for pack in ROUTING_PACKS:
        path = pack_path(pack["id"])
        installed = os.path.isfile(path) and os.path.getsize(path) > 0
        packs.append({
            "id": pack["id"], "name": pack["name"], "size": pack["size"],
            "kind": pack.get("kind", "state"),
            "warning": pack.get("warning"),
            "installed": installed,
            "installedBytes": os.path.getsize(path) if installed else 0,
        })
    return {"packs": packs, "engine": engine_available(),
            "canManage": can_manage, "download": dict(ROUTE_DL)}


def _valhalla_bin(name):
    for pat in (os.path.join(APP_DIR, ".venv", "lib", "python*",
                             "site-packages", "valhalla", "bin", name),
                os.path.join(APP_DIR, "pylibs", "valhalla", "bin", name)):
        for path in glob.glob(pat):
            if os.path.isfile(path):
                return path
    return name


def download_pack(pack):
    """Download the OSM extract from Geofabrik and build Valhalla
    tiles on the phone. No prebuilt pack hosting needed; the extract is
    deleted after the build, only the tile tar stays. Every failure
    lands in ROUTE_DL["error"] with the real reason for the UI."""
    extract = os.path.join(ROUTING_DIR, pack["id"] + ".osm.pbf")
    tiles_dir = os.path.join(ROUTING_DIR, "build-" + pack["id"])
    stage = "engine setup"
    try:
        os.makedirs(ROUTING_DIR, exist_ok=True)
        ROUTE_DL.update(state="engine", pack=pack["id"],
                        packName=pack["name"], downloaded=0, total=0,
                        error=None, startedAt=int(time.time()))
        ensure_engine()
        stage = "download"
        ROUTE_DL.update(state="downloading")
        tmp = extract + ".part"
        req = Request(pack["url"],
                      headers={"User-Agent": "nomad2go-routing"})
        done = 0
        try:
            with urlopen(req, timeout=120) as resp:
                ROUTE_DL["total"] = int(resp.headers.get("Content-Length") or 0)
                # Peak usage is extract + tiles dir + tar (~4x extract).
                if ROUTE_DL["total"]:
                    free = shutil.disk_usage(ROUTING_DIR).free
                    need = ROUTE_DL["total"] * 4
                    if free < need:
                        raise RuntimeError(
                            "not enough free space: need about %.1f GB free "
                            "during download+build, only %.1f GB available" %
                            (need / 1e9, free / 1e9))
                with open(tmp, "wb") as f:
                    while True:
                        chunk = resp.read(262144)
                        if not chunk:
                            break
                        f.write(chunk)
                        done += len(chunk)
                        ROUTE_DL["downloaded"] = done
        except RuntimeError:
            raise
        except Exception as e:
            raise RuntimeError("download from Geofabrik failed after "
                               "%.0f MB: %s: %s" %
                               (done / 1048576, type(e).__name__, e))
        if done == 0 or (ROUTE_DL["total"] and done < ROUTE_DL["total"]):
            raise RuntimeError("download incomplete: got %.0f MB of %.0f MB"
                               % (done / 1048576,
                                  ROUTE_DL["total"] / 1048576))
        os.replace(tmp, extract)
        stage = "tile build"
        ROUTE_DL.update(state="building")
        os.makedirs(tiles_dir, exist_ok=True)
        open(pack_path(pack["id"]), "ab").close()  # get_config wants it to exist
        from valhalla import get_config
        cfg = get_config(tile_dir=tiles_dir,
                         tile_extract=pack_path(pack["id"]))
        # Build config must not point at the (empty) tile tar or admin
        # DBs we don't ship; build_extract gets tile_extract back below.
        cfg.get("mjolnir", {}).pop("tile_extract", None)
        cfg.get("mjolnir", {}).pop("traffic_extract", None)
        try:
            cfg["mjolnir"]["data_processing"]["use_admin_db"] = False
        except (KeyError, TypeError):
            pass
        cfg_path = os.path.join(ROUTING_DIR, pack["id"] + "-config.json")
        with open(cfg_path, "w") as f:
            json.dump(cfg, f)
        threads = str(max(1, min(4, os.cpu_count() or 1)))
        run_checked([_valhalla_bin("valhalla_build_tiles"),
                     "-j", threads, "-c", cfg_path, extract],
                    "valhalla_build_tiles", 7200)
        cfg.setdefault("mjolnir", {})["tile_extract"] = pack_path(pack["id"])
        with open(cfg_path, "w") as f:
            json.dump(cfg, f)
        extract_bin = os.path.join(APP_DIR, ".venv", "bin",
                                   "valhalla_build_extract")
        if not os.path.isfile(extract_bin):
            extract_bin = _valhalla_bin("valhalla_build_extract")
        run_checked([extract_bin, "-c", cfg_path, "-O"],
                    "valhalla_build_extract", 1800)
        if not (os.path.isfile(pack_path(pack["id"])) and
                os.path.getsize(pack_path(pack["id"])) > 0):
            raise RuntimeError("tile build finished but produced no tile pack")
        _ACTORS.pop(pack["id"], None)
        ROUTE_DL.update(state="done", error=None)
    except Exception as e:
        try:
            if os.path.getsize(pack_path(pack["id"])) == 0:
                os.remove(pack_path(pack["id"]))
        except OSError:
            pass
        ROUTE_DL.update(state="error",
                        error="%s failed for %s: %s" %
                              (stage, pack["name"], e))
    finally:
        for path in (extract, extract + ".part"):
            try:
                os.remove(path)
            except OSError:
                pass
        shutil.rmtree(tiles_dir, ignore_errors=True)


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
                 if os.path.isfile(pack_path(p["id"]))
                 and os.path.getsize(pack_path(p["id"])) > 0]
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
        parsed = urlparse(self.path)
        path = unquote(parsed.path)
        if path == "/api/geocode":
            self.geocode_get(parse_qs(parsed.query))
            return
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
            self.send_json(403, {"error": "Routing pack management only "
                                 "works on the host phone itself — open "
                                 "Offline Maps from the dashboard on the "
                                 "host, not via a shared/LAN link."})
            return
        pack = next((p for p in ROUTING_PACKS
                     if p["id"] == data.get("id")), None)
        if not pack:
            self.send_json(404, {"error": "no such routing pack"})
            return
        if path == "/api/routing/delete":
            if (ROUTE_DL["state"] in ("engine", "downloading", "building")
                    and ROUTE_DL.get("pack") == pack["id"]):
                self.send_json(409, {"error": "%s is still downloading/"
                                     "building — wait for it to finish "
                                     "before deleting." % pack["name"]})
                return
            _ACTORS.pop(pack["id"], None)
            try:
                os.remove(pack_path(pack["id"]))
            except OSError:
                pass
            self.send_json(200, routing_status(True))
            return
        if ROUTE_DL["state"] in ("engine", "downloading", "building"):
            self.send_json(409, {"error": "%s is already %s — one pack "
                                 "at a time." %
                                 (ROUTE_DL.get("packName") or "A pack",
                                  ROUTE_DL["state"])})
            return
        threading.Thread(target=download_pack, args=(pack,),
                         daemon=True).start()
        self.send_json(202, routing_status(True))


    def geocode_get(self, params):
        q = (params.get("q") or [""])[0].strip()
        if not (2 <= len(q) <= 120):
            self.send_json(400, {"error": "search text must be 2-120 "
                                 "characters", "results": []})
            return
        lat = lng = None
        try:
            if params.get("lat") and params.get("lng"):
                lat = float(params["lat"][0])
                lng = float(params["lng"][0])
                if not (-90 <= lat <= 90 and -180 <= lng <= 180):
                    lat = lng = None
        except (TypeError, ValueError):
            lat = lng = None
        try:
            results, cached = geocode(q, lat, lng)
        except Exception as e:
            self.send_json(502, {
                "error": "Address search needs internet and this search "
                         "isn't saved yet (%s). Pick a saved pin, tap "
                         "the map, or use My location instead."
                         % type(e).__name__,
                "results": [], "cached": False, "offline": True})
            return
        self.send_json(200, {"results": results, "cached": cached,
                             "source": "saved search" if cached else
                             "OpenStreetMap Nominatim"})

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
