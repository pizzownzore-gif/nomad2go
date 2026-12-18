#!/usr/bin/env python3
"""Survival Guides: preloaded HTML quick guides + optional PDF manual pack.

Usage: server.py <port> <app_dir> <data_dir> [host]

Quick guides ship with the backend (guides_content.py) — no download.
The full public-domain PDF manuals are an optional one-time download
(~55 MB) into <data_dir>/manuals/, cached across backend updates.
If manuals/search-index.json exists (list of {file, page, text}),
search covers the manuals too and results link to the PDF page.

Only local requests (127.0.0.1) may trigger the pack download;
shared-mode remote users can read and search but not download.
"""
import html
import json
import os
import re
import sys
import threading
import urllib.request
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, unquote, urlparse

# Optional full-manuals pack. Donald: upload survival-manuals.zip
# (PDFs + search-index.json at zip root) as a GitHub Release asset
# with this tag/name, or change this URL to wherever it is hosted.
MANUALS_PACK_URL = (
    "https://github.com/pizzownzore-gif/nomad2go/releases/download/"
    "manuals-v1/survival-manuals.zip"
)
MANUALS_PACK_SIZE = "~55 MB"

PORT = int(sys.argv[1])
APP_DIR = os.path.abspath(sys.argv[2])
DATA_DIR = os.path.abspath(sys.argv[3])
HOST = sys.argv[4] if len(sys.argv) > 4 else "127.0.0.1"
MANUALS_DIR = os.path.join(DATA_DIR, "manuals")
INDEX_FILE = os.path.join(MANUALS_DIR, "search-index.json")

sys.path.insert(0, APP_DIR)
try:
    from guides_content import GUIDES
except ImportError:  # running straight from the repo copy
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    from guides_content import GUIDES

TAG_RE = re.compile(r"<[^>]+>")
for _g in GUIDES:
    _g["text"] = html.unescape(TAG_RE.sub(" ", _g["body"])).lower()

# ---- download state -------------------------------------------------
DL = {"state": "idle", "downloaded": 0, "total": 0, "error": None}
DL_LOCK = threading.Lock()


def manuals_present():
    try:
        return any(f.lower().endswith(".pdf") for f in os.listdir(MANUALS_DIR))
    except OSError:
        return False


def list_manuals():
    out = []
    try:
        for name in sorted(os.listdir(MANUALS_DIR)):
            full = os.path.join(MANUALS_DIR, name)
            if name.lower().endswith(".pdf") and os.path.isfile(full):
                out.append({"name": name, "size": os.path.getsize(full)})
    except OSError:
        pass
    return out


def download_pack():
    tmp_zip = os.path.join(DATA_DIR, "manuals-pack.zip.part")
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        req = urllib.request.Request(
            MANUALS_PACK_URL, headers={"User-Agent": "nomad2go-guides"})
        with urllib.request.urlopen(req, timeout=60) as resp, \
                open(tmp_zip, "wb") as out:
            total = int(resp.headers.get("Content-Length") or 0)
            with DL_LOCK:
                DL["total"] = total
            done = 0
            while True:
                chunk = resp.read(262144)
                if not chunk:
                    break
                out.write(chunk)
                done += len(chunk)
                with DL_LOCK:
                    DL["downloaded"] = done
        os.makedirs(MANUALS_DIR, exist_ok=True)
        manuals_root = os.path.abspath(MANUALS_DIR)
        with zipfile.ZipFile(tmp_zip) as zf:
            for member in zf.infolist():
                name = os.path.basename(member.filename)
                if not name or member.is_dir():
                    continue
                if not (name.lower().endswith(".pdf")
                        or name == "search-index.json"):
                    continue
                dest = os.path.abspath(os.path.join(MANUALS_DIR, name))
                if not dest.startswith(manuals_root + os.sep):
                    continue
                with zf.open(member) as src, open(dest, "wb") as dst:
                    while True:
                        chunk = src.read(262144)
                        if not chunk:
                            break
                        dst.write(chunk)
        os.remove(tmp_zip)
        with DL_LOCK:
            DL.update(state="done", error=None)
    except Exception as e:  # noqa: BLE001 - report any failure to UI
        try:
            os.remove(tmp_zip)
        except OSError:
            pass
        with DL_LOCK:
            DL.update(state="error", error=str(e)[:300])


# ---- search ---------------------------------------------------------
_index_cache = {"mtime": None, "entries": []}
INDEX_LOCK = threading.Lock()


def load_index():
    try:
        mtime = os.path.getmtime(INDEX_FILE)
    except OSError:
        return []
    with INDEX_LOCK:
        if _index_cache["mtime"] != mtime:
            try:
                with open(INDEX_FILE, encoding="utf-8", errors="replace") as f:
                    entries = json.load(f)
                _index_cache["entries"] = entries if isinstance(entries, list) else []
            except (OSError, ValueError):
                _index_cache["entries"] = []
            _index_cache["mtime"] = mtime
        return _index_cache["entries"]


def search(q):
    terms = [t for t in re.split(r"\W+", q.lower()) if len(t) > 1]
    if not terms:
        return {"guides": [], "manuals": []}
    guide_hits = []
    for g in GUIDES:
        score = sum(g["text"].count(t) + 5 * g["title"].lower().count(t)
                    for t in terms)
        if score:
            guide_hits.append({"id": g["id"], "title": g["title"],
                               "icon": g["icon"], "score": score})
    guide_hits.sort(key=lambda h: -h["score"])

    manual_hits = []
    for entry in load_index():
        text = str(entry.get("text") or "")
        low = text.lower()
        score = sum(low.count(t) for t in terms)
        if not score:
            continue
        pos = min((low.find(t) for t in terms if low.find(t) >= 0),
                  default=0)
        snippet = text[max(0, pos - 80):pos + 160].replace("\n", " ").strip()
        manual_hits.append({
            "file": str(entry.get("file") or ""),
            "page": entry.get("page"),
            "snippet": ("…" if pos > 80 else "") + snippet + "…",
            "score": score,
        })
    manual_hits.sort(key=lambda h: -h["score"])
    return {"guides": guide_hits[:15], "manuals": manual_hits[:30]}


# ---- UI -------------------------------------------------------------
PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Survival Guides</title>
<style>
:root{--bg:#14181d;--card:#1e242c;--text:#e8edf2;--muted:#9aa7b4;
--accent:#ffb454;--border:#323c47}
body.pip{--bg:#0a140a;--card:#102010;--text:#4dff6a;--muted:#2fae4a;
--accent:#4dff6a;--border:#1f4d2a}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);
font-family:system-ui,-apple-system,sans-serif;line-height:1.5}
.wrap{max-width:720px;margin:0 auto;padding:16px}
header{display:flex;align-items:center;gap:10px}
h1{font-size:1.4rem;margin:8px 0;flex:1}
button{background:var(--card);color:var(--text);border:1px solid var(--border);
border-radius:10px;padding:10px 14px;font-size:1rem;cursor:pointer}
button:active{border-color:var(--accent)}
#q{width:100%;padding:12px;font-size:1.05rem;border-radius:10px;
border:1px solid var(--border);background:var(--card);color:var(--text)}
.card{background:var(--card);border:1px solid var(--border);
border-radius:12px;padding:14px;margin:12px 0}
.guide-btn{display:block;width:100%;text-align:left;margin:8px 0}
.muted{color:var(--muted);font-size:.9rem}
a{color:var(--accent)}
#reader h3{margin:18px 0 6px;color:var(--accent)}
#reader li{margin:4px 0}
.src{margin-top:20px;padding-top:10px;border-top:1px solid var(--border)}
.snip{font-size:.92rem;color:var(--muted)}
.bar{height:10px;background:var(--bg);border:1px solid var(--border);
border-radius:6px;overflow:hidden;margin:8px 0}
.bar>div{height:100%;background:var(--accent);width:0%}
.err{color:#ff7a7a}
.hidden{display:none}
</style></head><body><div class="wrap">
<header><h1>🧭 Survival Guides</h1>
<button id="theme" title="Toggle Pip-Boy theme">☢️</button></header>
<input id="q" type="search" placeholder="Search guides and manuals…"
 autocomplete="off">
<div id="results"></div>
<div id="home">
 <div id="guide-list"></div>
 <div class="card" id="manuals-card">
  <h2 style="margin:4px 0">📚 Full manuals (PDF)</h2>
  <div id="manuals-body"><p class="muted">Loading…</p></div>
 </div>
 <p class="muted">Quick guides are preloaded and work offline.
 Distilled from public-domain US government manuals; sources noted
 in each guide. Not a substitute for professional training or
 emergency services.</p>
</div>
<div id="reader" class="hidden">
 <button id="back">← All guides</button>
 <h2 id="reader-title"></h2>
 <div id="reader-body"></div>
 <p class="src muted" id="reader-src"></p>
</div>
</div>
<script>
const $=id=>document.getElementById(id);
if(localStorage.getItem('guides-theme')==='pip')document.body.classList.add('pip');
$('theme').onclick=()=>{document.body.classList.toggle('pip');
 localStorage.setItem('guides-theme',
  document.body.classList.contains('pip')?'pip':'dark');};
let GUIDES=[];
async function loadGuides(){
 const r=await fetch('/api/guides'); GUIDES=await r.json();
 $('guide-list').innerHTML=GUIDES.map(g=>
  `<button class="guide-btn" onclick="openGuide('${g.id}')">
   ${g.icon} ${g.title}</button>`).join('');
}
function openGuide(id){
 const g=GUIDES.find(x=>x.id===id); if(!g)return;
 $('reader-title').textContent=g.icon+' '+g.title;
 $('reader-body').innerHTML=g.body;
 $('reader-src').textContent='Source: '+g.source;
 $('home').classList.add('hidden');$('results').innerHTML='';
 $('reader').classList.remove('hidden');window.scrollTo(0,0);
}
$('back').onclick=()=>{$('reader').classList.add('hidden');
 $('home').classList.remove('hidden');};
let timer=null;
$('q').addEventListener('input',e=>{
 clearTimeout(timer);
 const q=e.target.value.trim();
 if(q.length<2){$('results').innerHTML='';return;}
 timer=setTimeout(async()=>{
  const r=await fetch('/api/search?q='+encodeURIComponent(q));
  const d=await r.json();
  let h='';
  if(d.guides.length){h+='<div class="card"><b>Quick guides</b>'+
   d.guides.map(g=>`<button class="guide-btn"
    onclick="openGuide('${g.id}')">${g.icon} ${g.title}</button>`).join('')+'</div>';}
  if(d.manuals.length){h+='<div class="card"><b>Full manuals</b>'+
   d.manuals.map(m=>`<p><a href="/manuals/${encodeURIComponent(m.file)}#page=${m.page||1}"
    target="_blank">${m.file}${m.page?' — p. '+m.page:''}</a><br>
    <span class="snip">${m.snippet.replace(/</g,'&lt;')}</span></p>`).join('')+'</div>';}
  $('results').innerHTML=h||'<div class="card">No matches.</div>';
 },250);
});
function fmtMB(n){return (n/1048576).toFixed(1)+' MB';}
async function loadManuals(){
 const r=await fetch('/api/manuals'); const d=await r.json();
 const el=$('manuals-body');
 if(d.manuals.length){
  el.innerHTML='<p class="muted">Downloaded — available offline, '+
   'searchable above.</p>'+d.manuals.map(m=>
   `<p><a href="/manuals/${encodeURIComponent(m.name)}"
     target="_blank">📕 ${m.name}</a>
     <span class="muted">(${fmtMB(m.size)})</span></p>`).join('');
  return;
 }
 if(d.download.state==='downloading'){
  const pct=d.download.total?
   Math.round(100*d.download.downloaded/d.download.total):0;
  el.innerHTML=`<p>Downloading manuals… ${fmtMB(d.download.downloaded)}`+
   (d.download.total?` of ${fmtMB(d.download.total)} (${pct}%)`:'')+
   `</p><div class="bar"><div style="width:${pct}%"></div></div>`;
  setTimeout(loadManuals,1500); return;
 }
 let h=`<p class="muted">The complete public-domain manuals
  (FM 21-76 survival, first aid, field hygiene, water, FEMA
  preparedness, knots and more) as PDFs, with full-text search.
  One-time download, kept on this phone across updates.</p>`;
 if(d.download.state==='error')
  h+=`<p class="err">Download failed: ${String(d.download.error||'')
   .replace(/</g,'&lt;')}</p>`;
 if(d.canDownload)
  h+=`<button onclick="startDownload()">⬇ Download manuals (${d.packSize})</button>`;
 else
  h+='<p class="muted">Downloads can only be started on the phone '+
     'itself, not from a shared connection.</p>';
 el.innerHTML=h;
}
async function startDownload(){
 await fetch('/api/manuals/download',{method:'POST'});
 loadManuals();
}
loadGuides(); loadManuals();
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def is_local(self):
        return self.client_address[0] in ("127.0.0.1", "::1")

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
        if path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/guides":
            self.send_json(200, [
                {k: g[k] for k in ("id", "title", "icon", "source", "body")}
                for g in GUIDES])
        elif path == "/api/search":
            q = (parse_qs(parsed.query).get("q") or [""])[0][:200]
            self.send_json(200, search(q))
        elif path == "/api/manuals":
            with DL_LOCK:
                dl = dict(DL)
            self.send_json(200, {
                "manuals": list_manuals(),
                "download": dl,
                "canDownload": self.is_local(),
                "packSize": MANUALS_PACK_SIZE,
            })
        elif path.startswith("/manuals/"):
            self.serve_manual(path[len("/manuals/"):])
        else:
            self.send_error(404)

    def serve_manual(self, name):
        # basename only: no subdirs, no traversal
        name = os.path.basename(name)
        full = os.path.abspath(os.path.join(MANUALS_DIR, name))
        root = os.path.abspath(MANUALS_DIR)
        if (not full.startswith(root + os.sep)
                or not name.lower().endswith(".pdf")
                or not os.path.isfile(full)):
            self.send_error(404)
            return
        size = os.path.getsize(full)
        start, end = 0, size - 1
        range_header = self.headers.get("Range")
        if range_header and range_header.startswith("bytes="):
            spec = range_header[len("bytes="):].split(",")[0]
            lo, _, hi = spec.partition("-")
            try:
                if lo:
                    start = int(lo)
                    end = int(hi) if hi else size - 1
                elif hi:
                    start = max(0, size - int(hi))
            except ValueError:
                self.send_error(416)
                return
            if start > end or start >= size:
                self.send_error(416)
                return
            end = min(end, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        else:
            self.send_response(200)
        self.send_header("Content-Type", "application/pdf")
        self.send_header("Content-Length", str(end - start + 1))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header(
            "Content-Disposition",
            f"inline; filename*=UTF-8''{quote(name)}")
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
        if path != "/api/manuals/download":
            self.send_error(404)
            return
        if not self.is_local():
            self.send_json(403, {
                "error": "downloads can only be started on the phone itself"})
            return
        with DL_LOCK:
            if DL["state"] == "downloading":
                self.send_json(409, {"error": "download already running"})
                return
            DL.update(state="downloading", downloaded=0, total=0, error=None)
        threading.Thread(target=download_pack, daemon=True).start()
        self.send_json(202, {"state": "downloading"})


if __name__ == "__main__":
    os.makedirs(DATA_DIR, exist_ok=True)
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
