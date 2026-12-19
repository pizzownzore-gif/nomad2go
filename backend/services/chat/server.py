#!/usr/bin/env python3
"""Local Chat: single-room LAN chat hosted on the phone.

Usage: server.py <port> <app_dir> <data_dir> [host]

Local network only by design: no accounts, no internet calls, no
external resources. In shared mode other devices on the network can
open this card from the dashboard and join; in local mode it is just
the phone itself. History is an append-only JSONL file in data_dir,
so it survives backend updates. Live updates use Server-Sent Events;
the page falls back to polling if SSE fails.
"""
import json
import os
import queue
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, unquote, urlparse

PORT = int(sys.argv[1])
APP_DIR = os.path.abspath(sys.argv[2])
DATA_DIR = os.path.abspath(sys.argv[3])
HOST = sys.argv[4] if len(sys.argv) > 4 else "127.0.0.1"
MESSAGES_FILE = os.path.join(DATA_DIR, "messages.jsonl")

MAX_NAME = 40
MAX_TEXT = 2000
MAX_BODY = 16384
SERVE_LAST = 500          # messages handed to a fresh page load
KEEP_LAST = 1000          # messages kept in memory / after pruning
PRUNE_AT = 2000           # file lines that trigger a prune rewrite
PRESENCE_TTL = 30         # seconds a name counts as "here"

LOCK = threading.Lock()
MESSAGES = []             # list of {id, name, text, ts}, oldest first
NEXT_ID = 1
SUBSCRIBERS = set()       # queue.Queue per SSE connection
PRESENCE = {}             # name -> last-seen epoch seconds


def load_history():
    global NEXT_ID
    try:
        with open(MESSAGES_FILE, encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError:
        return
    for line in lines[-KEEP_LAST:]:
        try:
            m = json.loads(line)
            msg = {"id": int(m["id"]), "name": str(m["name"]),
                   "text": str(m["text"]), "ts": float(m["ts"])}
        except (ValueError, KeyError, TypeError):
            continue
        MESSAGES.append(msg)
        NEXT_ID = max(NEXT_ID, msg["id"] + 1)
    if len(lines) > PRUNE_AT:
        prune_file()


def prune_file():
    """Rewrite the JSONL keeping only the newest KEEP_LAST messages.
    Caller must hold LOCK (or be in startup, before serving)."""
    tmp = MESSAGES_FILE + ".tmp"
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            for m in MESSAGES[-KEEP_LAST:]:
                f.write(json.dumps(m, ensure_ascii=False) + "\n")
        os.replace(tmp, MESSAGES_FILE)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


def presence_list():
    now = time.time()
    with LOCK:
        stale = [n for n, t in PRESENCE.items() if now - t > PRESENCE_TTL]
        for n in stale:
            del PRESENCE[n]
        return sorted(PRESENCE)


def touch_presence(name):
    if name:
        with LOCK:
            PRESENCE[name] = time.time()


def add_message(name, text):
    global NEXT_ID
    with LOCK:
        msg = {"id": NEXT_ID, "name": name, "text": text,
               "ts": time.time()}
        NEXT_ID += 1
        MESSAGES.append(msg)
        if len(MESSAGES) > KEEP_LAST:
            del MESSAGES[:len(MESSAGES) - KEEP_LAST]
        PRESENCE[name] = msg["ts"]
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(MESSAGES_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(msg, ensure_ascii=False) + "\n")
            if msg["id"] % 500 == 0 and \
                    os.path.getsize(MESSAGES_FILE) > 4 * 1024 * 1024:
                prune_file()
        except OSError:
            pass  # chat keeps working in memory even if disk fails
        subs = list(SUBSCRIBERS)
    for q in subs:
        try:
            q.put_nowait(msg)
        except queue.Full:
            pass
    return msg


PAGE = """<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Local Chat</title>
<style>
:root{--bg:#14181d;--card:#1e242c;--text:#e8edf2;--muted:#9aa7b4;
--accent:#ffb454;--border:#323c47;--mine:#2a3a2e}
body.pip{--bg:#0a140a;--card:#102010;--text:#4dff6a;--muted:#2fae4a;
--accent:#4dff6a;--border:#1f4d2a;--mine:#14301a}
*{box-sizing:border-box}
html,body{height:100%}
body{margin:0;background:var(--bg);color:var(--text);
font-family:system-ui,-apple-system,sans-serif;line-height:1.45;
display:flex;flex-direction:column}
header{padding:10px 14px;border-bottom:1px solid var(--border);
display:flex;align-items:center;gap:10px}
header h1{font-size:1.25rem;margin:0;flex:1}
button{background:var(--card);color:var(--text);
border:1px solid var(--border);border-radius:10px;
padding:10px 14px;font-size:1rem;cursor:pointer;min-height:44px}
button:active{border-color:var(--accent)}
#about{padding:8px 14px;color:var(--muted);font-size:.9rem;
border-bottom:1px solid var(--border)}
#presence{padding:6px 14px;color:var(--muted);font-size:.9rem;
border-bottom:1px solid var(--border)}
#presence b{color:var(--accent)}
#log{flex:1;overflow-y:auto;padding:12px 14px}
.msg{margin:0 0 10px;max-width:88%}
.msg .who{font-size:.85rem;color:var(--accent);font-weight:600}
.msg .when{font-size:.78rem;color:var(--muted);margin-left:6px}
.msg .body{background:var(--card);border:1px solid var(--border);
border-radius:12px;padding:8px 12px;white-space:pre-wrap;
word-wrap:break-word;margin-top:2px}
.msg.mine{margin-left:auto}
.msg.mine .body{background:var(--mine)}
.msg.mine .who{text-align:right}
#empty{color:var(--muted);text-align:center;margin-top:40px}
#composer{display:flex;gap:8px;padding:10px 12px;
border-top:1px solid var(--border)}
#text{flex:1;padding:12px;font-size:1.05rem;border-radius:10px;
border:1px solid var(--border);background:var(--card);
color:var(--text);min-height:48px}
#send{background:var(--accent);color:#14181d;font-weight:700;
border:none;padding:0 20px}
body.pip #send{color:#0a140a}
#namebar{display:flex;gap:8px;padding:12px;
border-bottom:1px solid var(--border);align-items:center;
flex-wrap:wrap}
#namebar input{flex:1;min-width:160px;padding:12px;font-size:1.05rem;
border-radius:10px;border:1px solid var(--border);
background:var(--card);color:var(--text);min-height:48px}
.hidden{display:none!important}
.err{color:#ff7a7a;font-size:.9rem;padding:0 14px}
</style></head><body>
<header><h1>💬 Local Chat</h1>
<button id="changename" title="Change your display name">👤</button>
<button id="theme" title="Toggle Pip-Boy theme">☢️</button></header>
<div id="about">Local network chat, hosted on this phone — works
fully offline, no accounts. In shared mode, others on this network
can join from the dashboard.</div>
<div id="namebar" class="hidden">
 <span>Your name:</span>
 <input id="name" maxlength="40" placeholder="e.g. Donald"
  autocomplete="off">
 <button id="savename">Join chat</button>
</div>
<div id="presence">Connecting…</div>
<div id="log"><p id="empty" class="hidden">No messages yet — say hi!</p></div>
<p id="err" class="err hidden"></p>
<div id="composer">
 <input id="text" maxlength="2000" placeholder="Message…"
  autocomplete="off" enterkeyhint="send">
 <button id="send">Send</button>
</div>
<script>
const $=id=>document.getElementById(id);
if((localStorage.getItem('chat-theme')||
    localStorage.getItem('guides-theme'))==='pip')
 document.body.classList.add('pip');
$('theme').onclick=()=>{document.body.classList.toggle('pip');
 localStorage.setItem('chat-theme',
  document.body.classList.contains('pip')?'pip':'dark');};
let myName=localStorage.getItem('chat-name')||'';
let lastId=0;
const seen=new Set();
function showNamebar(show){$('namebar').classList.toggle('hidden',!show);
 if(show){$('name').value=myName;$('name').focus();}}
$('changename').onclick=()=>showNamebar(true);
$('savename').onclick=()=>{
 const n=$('name').value.trim().slice(0,40);
 if(!n)return;
 myName=n;localStorage.setItem('chat-name',n);
 showNamebar(false);heartbeat();$('text').focus();};
$('name').addEventListener('keydown',e=>{
 if(e.key==='Enter')$('savename').click();});
if(!myName)showNamebar(true);
function fmtTime(ts){
 const d=new Date(ts*1000),today=new Date();
 const t=d.toLocaleTimeString([],{hour:'numeric',minute:'2-digit'});
 return d.toDateString()===today.toDateString()?t:
  d.toLocaleDateString([],{month:'short',day:'numeric'})+' '+t;}
function addMsg(m){
 if(seen.has(m.id))return;
 seen.add(m.id);lastId=Math.max(lastId,m.id);
 $('empty').classList.add('hidden');
 const wrap=document.createElement('div');
 wrap.className='msg'+(m.name===myName?' mine':'');
 const who=document.createElement('div');who.className='who';
 who.textContent=m.name;
 const when=document.createElement('span');when.className='when';
 when.textContent=fmtTime(m.ts);who.appendChild(when);
 const body=document.createElement('div');body.className='body';
 body.textContent=m.text;
 wrap.appendChild(who);wrap.appendChild(body);
 const log=$('log');
 const nearBottom=log.scrollHeight-log.scrollTop-log.clientHeight<160;
 log.appendChild(wrap);
 if(nearBottom||m.name===myName)log.scrollTop=log.scrollHeight;}
function showPresence(names){
 const el=$('presence');el.textContent='';
 const b=document.createElement('b');
 b.textContent='🟢 '+names.length+' here';
 el.appendChild(b);
 if(names.length)el.appendChild(
  document.createTextNode(' — '+names.join(', ')));}
async function fetchSince(){
 const r=await fetch('/api/messages?since='+lastId);
 if(!r.ok)throw new Error('fetch failed');
 const d=await r.json();
 d.messages.forEach(addMsg);
 if(!d.messages.length&&lastId===0)
  $('empty').classList.remove('hidden');
 showPresence(d.presence||[]);}
async function heartbeat(){
 if(!myName)return;
 try{const r=await fetch('/api/presence',{method:'POST',
  headers:{'Content-Type':'application/json'},
  body:JSON.stringify({name:myName})});
  if(r.ok)showPresence((await r.json()).presence||[]);}catch(e){}}
let polling=null;
function startPolling(){
 if(polling)return;
 polling=setInterval(()=>fetchSince().catch(()=>{}),3000);}
function startStream(){
 try{
  const es=new EventSource('/api/stream');
  es.onmessage=e=>{try{addMsg(JSON.parse(e.data));}catch(err){}};
  es.onerror=()=>{startPolling();};
 }catch(e){startPolling();}}
async function send(){
 const text=$('text').value.trim();
 if(!text)return;
 if(!myName){showNamebar(true);return;}
 $('err').classList.add('hidden');
 try{
  const r=await fetch('/api/messages',{method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify({name:myName,text:text})});
  const d=await r.json();
  if(!r.ok)throw new Error(d.error||'send failed');
  $('text').value='';addMsg(d.message);
 }catch(e){
  $('err').textContent='Could not send: '+e.message;
  $('err').classList.remove('hidden');}}
$('send').onclick=send;
$('text').addEventListener('keydown',e=>{
 if(e.key==='Enter')send();});
fetchSince().catch(()=>startPolling());
startStream();
heartbeat();setInterval(heartbeat,10000);
</script></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        if length <= 0 or length > MAX_BODY:
            return None
        try:
            data = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        return data if isinstance(data, dict) else None

    @staticmethod
    def clean_name(raw):
        if not isinstance(raw, str):
            return ""
        return " ".join(raw.split())[:MAX_NAME].strip()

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
        elif path == "/api/messages":
            try:
                since = int((parse_qs(parsed.query).get("since")
                             or ["0"])[0])
            except ValueError:
                since = 0
            with LOCK:
                msgs = [m for m in MESSAGES if m["id"] > since]
            self.send_json(200, {"messages": msgs[-SERVE_LAST:],
                                 "presence": presence_list()})
        elif path == "/api/stream":
            self.stream()
        else:
            self.send_error(404)

    def stream(self):
        q = queue.Queue(maxsize=200)
        with LOCK:
            SUBSCRIBERS.add(q)
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            self.wfile.write(b": connected\n\n")
            self.wfile.flush()
            while True:
                try:
                    msg = q.get(timeout=15)
                    data = json.dumps(msg, ensure_ascii=False)
                    self.wfile.write(f"data: {data}\n\n".encode())
                except queue.Empty:
                    self.wfile.write(b": heartbeat\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass
        finally:
            with LOCK:
                SUBSCRIBERS.discard(q)

    def do_POST(self):
        path = unquote(urlparse(self.path).path)
        if path == "/api/messages":
            data = self.read_json()
            if data is None:
                self.send_json(400, {"error": "invalid request"})
                return
            name = self.clean_name(data.get("name"))
            text = data.get("text")
            text = text.strip() if isinstance(text, str) else ""
            if not name:
                self.send_json(400, {"error": "pick a display name first"})
                return
            if not text:
                self.send_json(400, {"error": "message is empty"})
                return
            if len(text) > MAX_TEXT:
                self.send_json(400, {
                    "error": f"message too long (max {MAX_TEXT} characters)"})
                return
            self.send_json(201, {"message": add_message(name, text)})
        elif path == "/api/presence":
            data = self.read_json() or {}
            touch_presence(self.clean_name(data.get("name")))
            self.send_json(200, {"presence": presence_list()})
        else:
            self.send_error(404)


if __name__ == "__main__":
    os.makedirs(DATA_DIR, exist_ok=True)
    load_history()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
