#!/usr/bin/env python3
"""Local Chat: LAN chat room + private direct messages, hosted on the phone.

Usage: server.py <port> <app_dir> <data_dir> [host]

Local network only by design: no accounts, no internet calls, no
external resources. In shared mode other devices on the network can
open this card from the dashboard and join; in local mode it is just
the phone itself. History is an append-only JSONL file in data_dir,
so it survives backend updates. Live updates use Server-Sent Events;
the page falls back to polling if SSE fails.

Identity is a random per-browser client ID (localStorage), separate
from the changeable display name. A message with a `to` client ID is
a private DM: the server only ever sends it to the sender's and the
recipient's devices (filtered in both GET /api/messages and the SSE
stream). With no accounts, anyone could still pick the same display
name as someone else — identity is per-device, not per-person.
"""
import json
import os
import queue
import re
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
PRESENCE_TTL = 30         # seconds a person counts as "here"
ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")

LOCK = threading.Lock()
MESSAGES = []             # {id, name, text, ts, fromId, to}, oldest first
NEXT_ID = 1
SUBSCRIBERS = {}          # queue.Queue -> client id (or None) per SSE conn
PRESENCE = {}             # client id -> {id, name, lastSeen}


def valid_id(raw):
    return raw if isinstance(raw, str) and ID_RE.match(raw) else None


def visible_to(msg, me):
    """Public messages for everyone; DMs only for sender/recipient."""
    if not msg.get("to"):
        return True
    return bool(me) and me in (msg.get("fromId"), msg["to"])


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
            # Old messages have no fromId/to: treated as public.
            msg = {"id": int(m["id"]), "name": str(m["name"]),
                   "text": str(m["text"]), "ts": float(m["ts"]),
                   "fromId": valid_id(m.get("fromId")),
                   "to": valid_id(m.get("to"))}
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
        stale = [i for i, p in PRESENCE.items()
                 if now - p["lastSeen"] > PRESENCE_TTL]
        for i in stale:
            del PRESENCE[i]
        people = [dict(p) for p in PRESENCE.values()]
    return sorted(people, key=lambda p: p["name"].lower())


def touch_presence(client_id, name):
    if client_id and name:
        with LOCK:
            PRESENCE[client_id] = {"id": client_id, "name": name,
                                   "lastSeen": time.time()}


def add_message(name, text, from_id=None, to=None):
    global NEXT_ID
    with LOCK:
        msg = {"id": NEXT_ID, "name": name, "text": text,
               "ts": time.time(), "fromId": from_id, "to": to}
        NEXT_ID += 1
        MESSAGES.append(msg)
        if len(MESSAGES) > KEEP_LAST:
            del MESSAGES[:len(MESSAGES) - KEEP_LAST]
        if from_id:
            PRESENCE[from_id] = {"id": from_id, "name": name,
                                 "lastSeen": msg["ts"]}
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            with open(MESSAGES_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps(msg, ensure_ascii=False) + "\n")
            if msg["id"] % 500 == 0 and \
                    os.path.getsize(MESSAGES_FILE) > 4 * 1024 * 1024:
                prune_file()
        except OSError:
            pass  # chat keeps working in memory even if disk fails
        # Filter per connection: a DM is only queued for the sender's
        # and recipient's streams, never broadcast to anyone else.
        subs = [q for q, me in SUBSCRIBERS.items() if visible_to(msg, me)]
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
border-bottom:1px solid var(--border);display:flex;flex-wrap:wrap;
gap:6px;align-items:center}
#presence b{color:var(--accent)}
.person{padding:4px 10px;min-height:32px;border-radius:999px;
font-size:.9rem}
#tabs{display:flex;gap:8px;padding:8px 12px;
border-bottom:1px solid var(--border)}
#tabs button{flex:1;font-weight:600}
#tabs button.active{border-color:var(--accent);color:var(--accent)}
.badge{background:var(--accent);color:#14181d;border-radius:999px;
padding:0 8px;margin-left:6px;font-size:.85rem;font-weight:700}
body.pip .badge{color:#0a140a}
#threadhead{padding:8px 14px;border-bottom:1px solid var(--border);
display:flex;align-items:center;gap:10px}
#threadhead .who{font-weight:700;flex:1}
#dmnote{padding:6px 14px;color:var(--muted);font-size:.85rem;
border-bottom:1px solid var(--border)}
#log{flex:1;overflow-y:auto;padding:12px 14px}
.msg{margin:0 0 10px;max-width:88%}
.msg .who{font-size:.85rem;color:var(--accent);font-weight:600;
background:none;border:none;padding:2px 0;min-height:0;text-align:left}
.msg .when{font-size:.78rem;color:var(--muted);margin-left:6px;
font-weight:400}
.msg .body{background:var(--card);border:1px solid var(--border);
border-radius:12px;padding:8px 12px;white-space:pre-wrap;
word-wrap:break-word;margin-top:2px}
.msg.mine{margin-left:auto}
.msg.mine .body{background:var(--mine)}
.msg.mine .who{display:block;text-align:right;width:100%}
#empty{color:var(--muted);text-align:center;margin-top:40px}
.dmrow{display:flex;align-items:center;gap:10px;width:100%;
text-align:left;margin:0 0 8px;padding:12px}
.dmrow .nm{font-weight:700}
.dmrow .pv{color:var(--muted);font-size:.9rem;flex:1;
white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.sect{color:var(--muted);font-size:.85rem;margin:14px 0 8px;
text-transform:uppercase;letter-spacing:.05em}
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
can join from the dashboard. Tap a person's name for a private chat:
it shows only on your two devices. Identity is per-device and anyone
could pick the same display name, so check who you're talking to.</div>
<div id="namebar" class="hidden">
 <span>Your name:</span>
 <input id="name" maxlength="40" placeholder="e.g. Donald"
  autocomplete="off">
 <button id="savename">Join chat</button>
</div>
<div id="presence">Connecting…</div>
<div id="tabs">
 <button id="tab-everyone" class="active">Everyone</button>
 <button id="tab-private">🔒 Private</button>
</div>
<div id="threadhead" class="hidden">
 <button id="back">← Back</button>
 <span class="who" id="threadwho"></span>
</div>
<div id="dmnote" class="hidden"></div>
<div id="log"><p id="empty" class="hidden">No messages yet — say hi!</p></div>
<p id="err" class="err hidden"></p>
<div id="composer">
 <input id="text" maxlength="2000" placeholder="Message everyone…"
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
let myId=localStorage.getItem('chat-id')||'';
if(!/^[A-Za-z0-9_-]{8,64}$/.test(myId)){
 myId=(window.crypto&&crypto.randomUUID)?crypto.randomUUID():
  'id-'+Date.now().toString(36)+'-'+
  Math.random().toString(36).slice(2,14);
 localStorage.setItem('chat-id',myId);}
let myName=localStorage.getItem('chat-name')||'';
let lastId=0;
const seen=new Set(), all=[];
let presence=[];
let view='everyone';           // 'everyone' | 'dms' | partner client id
const partners={};             // id -> {name, unread}
try{Object.assign(partners,
 JSON.parse(localStorage.getItem('chat-partners')||'{}'));}catch(e){}
function savePartners(){
 const slim={};
 for(const id in partners)slim[id]={name:partners[id].name};
 localStorage.setItem('chat-partners',JSON.stringify(slim));}
function partner(id,name){
 if(!partners[id])partners[id]={name:name||'Someone',unread:0};
 if(name&&partners[id].name!==name){partners[id].name=name;savePartners();}
 return partners[id];}
function showNamebar(show){$('namebar').classList.toggle('hidden',!show);
 if(show){$('name').value=myName;$('name').focus();}}
$('changename').onclick=()=>showNamebar(true);
$('savename').onclick=()=>{
 const n=$('name').value.trim().slice(0,40);
 if(!n)return;
 myName=n;localStorage.setItem('chat-name',n);
 showNamebar(false);heartbeat();render();$('text').focus();};
$('name').addEventListener('keydown',e=>{
 if(e.key==='Enter')$('savename').click();});
if(!myName)showNamebar(true);
function fmtTime(ts){
 const d=new Date(ts*1000),today=new Date();
 const t=d.toLocaleTimeString([],{hour:'numeric',minute:'2-digit'});
 return d.toDateString()===today.toDateString()?t:
  d.toLocaleDateString([],{month:'short',day:'numeric'})+' '+t;}
function isMine(m){return m.fromId?m.fromId===myId:m.name===myName;}
function inView(m){
 if(view==='everyone')return !m.to;
 if(view==='dms')return false;
 return !!m.to&&((m.fromId===myId&&m.to===view)||
  (m.fromId===view&&m.to===myId));}
function msgEl(m){
 const wrap=document.createElement('div');
 wrap.className='msg'+(isMine(m)?' mine':'');
 const who=document.createElement('button');who.className='who';
 who.textContent=m.name;
 if(m.fromId&&m.fromId!==myId){
  who.title='Private chat with '+m.name;
  who.onclick=()=>openDM(m.fromId,m.name);}
 const when=document.createElement('span');when.className='when';
 when.textContent=fmtTime(m.ts);who.appendChild(when);
 const body=document.createElement('div');body.className='body';
 body.textContent=m.text;
 wrap.appendChild(who);wrap.appendChild(body);
 return wrap;}
function render(){
 const log=$('log');
 const nearBottom=log.scrollHeight-log.scrollTop-log.clientHeight<160;
 log.textContent='';
 $('tab-everyone').classList.toggle('active',view==='everyone');
 $('tab-private').classList.toggle('active',view!=='everyone');
 const totalUnread=Object.values(partners)
  .reduce((s,p)=>s+(p.unread||0),0);
 $('tab-private').textContent='🔒 Private';
 if(totalUnread){
  const b=document.createElement('span');b.className='badge';
  b.textContent=totalUnread;$('tab-private').appendChild(b);}
 const inDM=view!=='everyone'&&view!=='dms';
 $('threadhead').classList.toggle('hidden',!inDM);
 $('dmnote').classList.toggle('hidden',!inDM);
 $('composer').classList.toggle('hidden',view==='dms');
 if(inDM){
  const nm=partner(view).name;
  $('threadwho').textContent='🔒 '+nm;
  $('dmnote').textContent=
   'Private — only you and '+nm+' see this.';
  $('text').placeholder='Message '+nm+'…';
 }else $('text').placeholder='Message everyone…';
 if(view==='dms'){renderDMList(log);return;}
 const msgs=all.filter(inView);
 if(!msgs.length){
  const p=document.createElement('p');p.id='empty';
  p.textContent=inDM?'No private messages yet — say hi!':
   'No messages yet — say hi!';
  log.appendChild(p);return;}
 msgs.forEach(m=>log.appendChild(msgEl(m)));
 if(nearBottom||msgs.length&&isMine(msgs[msgs.length-1]))
  log.scrollTop=log.scrollHeight;}
function renderDMList(log){
 const online=presence.filter(p=>p.id&&p.id!==myId);
 const convos=Object.keys(partners)
  .filter(id=>id!==myId)
  .sort((a,b)=>lastTs(b)-lastTs(a));
 function lastTs(id){
  let t=0;for(const m of all)
   if(m.to&&(m.fromId===id||m.to===id))t=Math.max(t,m.ts);
  return t;}
 function preview(id){
  let last=null;for(const m of all)
   if(m.to&&(m.fromId===id||m.to===id))last=m;
  return last?(isMine(last)?'You: ':'')+last.text:'';}
 function row(id,name){
  const p=partner(id,name);
  const b=document.createElement('button');b.className='dmrow';
  const nm=document.createElement('span');nm.className='nm';
  nm.textContent='🔒 '+p.name;b.appendChild(nm);
  const pv=document.createElement('span');pv.className='pv';
  pv.textContent=preview(id);b.appendChild(pv);
  if(p.unread){
   const bd=document.createElement('span');bd.className='badge';
   bd.textContent=p.unread;b.appendChild(bd);}
  b.onclick=()=>openDM(id,p.name);
  return b;}
 if(convos.length){
  const s=document.createElement('div');s.className='sect';
  s.textContent='Your private chats';log.appendChild(s);
  convos.forEach(id=>log.appendChild(row(id)));}
 const fresh=online.filter(p=>!convos.includes(p.id));
 if(fresh.length){
  const s=document.createElement('div');s.className='sect';
  s.textContent='Online now — tap to chat privately';
  log.appendChild(s);
  fresh.forEach(p=>log.appendChild(row(p.id,p.name)));}
 if(!convos.length&&!fresh.length){
  const p=document.createElement('p');p.id='empty';
  p.textContent='No private chats yet. When someone else is here, '+
   'tap their name to start one.';
  log.appendChild(p);}}
function openDM(id,name){
 partner(id,name).unread=0;savePartners();
 view=id;render();$('text').focus();}
$('tab-everyone').onclick=()=>{view='everyone';render();};
$('tab-private').onclick=()=>{view='dms';render();};
$('back').onclick=()=>{view='dms';render();};
function addMsg(m){
 if(seen.has(m.id))return;
 seen.add(m.id);lastId=Math.max(lastId,m.id);all.push(m);
 if(m.to&&m.fromId&&m.fromId!==myId){
  const p=partner(m.fromId,m.name);
  if(view!==m.fromId)p.unread=(p.unread||0)+1;}
 if(m.to&&m.to!==myId)partner(m.to);
 render();}
function showPresence(people){
 presence=people||[];
 presence.forEach(p=>{if(p.id&&partners[p.id])partner(p.id,p.name);});
 const el=$('presence');el.textContent='';
 const b=document.createElement('b');
 b.textContent='🟢 '+presence.length+' here';
 el.appendChild(b);
 presence.forEach(p=>{
  if(!p.id||p.id===myId){
   el.appendChild(document.createTextNode(
    ' '+(p.id===myId?p.name+' (you)':p.name)));
   return;}
  const btn=document.createElement('button');
  btn.className='person';btn.textContent='🔒 '+p.name;
  btn.title='Private chat with '+p.name;
  btn.onclick=()=>openDM(p.id,p.name);
  el.appendChild(btn);});
 if(view==='dms')render();}
async function fetchSince(){
 const r=await fetch('/api/messages?since='+lastId+'&me='+
  encodeURIComponent(myId));
 if(!r.ok)throw new Error('fetch failed');
 const d=await r.json();
 (d.messages||[]).forEach(m=>{
  if(seen.has(m.id))return;
  seen.add(m.id);lastId=Math.max(lastId,m.id);all.push(m);
  if(m.to&&m.fromId&&m.fromId!==myId)partner(m.fromId,m.name);
  if(m.to&&m.to!==myId)partner(m.to);});
 showPresence(d.presence||[]);
 render();}
async function heartbeat(){
 if(!myName)return;
 try{const r=await fetch('/api/presence',{method:'POST',
  headers:{'Content-Type':'application/json'},
  body:JSON.stringify({id:myId,name:myName})});
  if(r.ok)showPresence((await r.json()).presence||[]);}catch(e){}}
let polling=null;
function startPolling(){
 if(polling)return;
 polling=setInterval(()=>fetchSince().catch(()=>{}),3000);}
function startStream(){
 try{
  const es=new EventSource('/api/stream?me='+
   encodeURIComponent(myId));
  es.onmessage=e=>{try{addMsg(JSON.parse(e.data));}catch(err){}};
  es.onerror=()=>{startPolling();};
 }catch(e){startPolling();}}
async function send(){
 const text=$('text').value.trim();
 if(!text)return;
 if(!myName){showNamebar(true);return;}
 $('err').classList.add('hidden');
 const payload={name:myName,text:text,fromId:myId};
 if(view!=='everyone'&&view!=='dms')payload.to=view;
 try{
  const r=await fetch('/api/messages',{method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify(payload)});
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
        query = parse_qs(parsed.query)
        if path == "/":
            body = PAGE.encode()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif path == "/api/messages":
            try:
                since = int((query.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            me = valid_id((query.get("me") or [None])[0])
            with LOCK:
                msgs = [m for m in MESSAGES
                        if m["id"] > since and visible_to(m, me)]
            self.send_json(200, {"messages": msgs[-SERVE_LAST:],
                                 "presence": presence_list()})
        elif path == "/api/stream":
            self.stream(valid_id((query.get("me") or [None])[0]))
        else:
            self.send_error(404)

    def stream(self, me):
        q = queue.Queue(maxsize=200)
        with LOCK:
            SUBSCRIBERS[q] = me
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
                SUBSCRIBERS.pop(q, None)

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
            from_id = data.get("fromId")
            to = data.get("to")
            if from_id is not None and not valid_id(from_id):
                self.send_json(400, {"error": "invalid sender id"})
                return
            if to is not None:
                if not valid_id(to):
                    self.send_json(400, {"error": "invalid recipient id"})
                    return
                if not from_id:
                    self.send_json(400, {
                        "error": "private messages need a sender id"})
                    return
                if to == from_id:
                    self.send_json(400, {
                        "error": "you can't private-message yourself"})
                    return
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
            self.send_json(201, {"message": add_message(
                name, text, from_id, to)})
        elif path == "/api/presence":
            data = self.read_json() or {}
            touch_presence(valid_id(data.get("id")),
                           self.clean_name(data.get("name")))
            self.send_json(200, {"presence": presence_list()})
        else:
            self.send_error(404)


if __name__ == "__main__":
    os.makedirs(DATA_DIR, exist_ok=True)
    load_history()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
