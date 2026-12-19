#!/usr/bin/env python3
"""Local Chat: LAN chat room + private direct messages, hosted on the phone.

Usage: server.py <port> <app_dir> <data_dir> [host]

Local network only by design: no internet calls, no external
resources. In shared mode other devices on the network can open this
card from the dashboard; in local mode it is just the phone itself.
History is an append-only JSONL file in data_dir, so it survives
backend updates. Live updates use Server-Sent Events; the page falls
back to polling if SSE fails.

Accounts only — no guest chat. Username + password, stored on the
host as a salted pbkdf2 hash (never plaintext). Identity id is
"account_<username>", stable across browsers/devices: log in on the
tablet and you are the same person, same private threads. Every
chat endpoint (posting, presence, reading public or private
messages, the SSE stream) requires a valid session token.

The FIRST account ever registered is the admin (the host owner
should register first). The admin gets a Manage panel: list
accounts, delete accounts, reset forgotten passwords, and clear
history. Messages from deleted accounts stay in history under
their username, and the other party can still read those private
threads; a deleted username that later re-registers is a fresh
account and does not inherit the old threads.

Factory reset: the admin can wipe accounts, sessions, identities
and all history from the Manage panel (type-to-confirm), returning
chat to first-run state — the next registered account is admin.
Lost-admin escape hatch for the host owner: create an empty file
named RESET_CHAT in the chat data dir (on-phone, inside Debian:
~/pocket-nomad/data/chat/RESET_CHAT) and restart chat — at startup
everything is wiped and the flag removed. Equivalently, stop chat
and delete the contents of ~/pocket-nomad/data/chat/, then start
it again.

Legacy guest messages from before accounts-only remain in history
showing their stored names, but guests can no longer post or read.
A message with a `to` id is a private DM: the server only ever
sends it to the sender and the recipient (filtered in both
GET /api/messages and the SSE stream).
"""
import hashlib
import hmac
import json
import os
import queue
import re
import secrets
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
IDENTITIES_FILE = os.path.join(DATA_DIR, "identities.json")
ACCOUNTS_FILE = os.path.join(DATA_DIR, "accounts.json")
SESSIONS_FILE = os.path.join(DATA_DIR, "sessions.json")
RESET_FLAG = os.path.join(DATA_DIR, "RESET_CHAT")

MAX_NAME = 40
MAX_TEXT = 2000
MAX_BODY = 16384
SERVE_LAST = 500          # messages handed to a fresh page load
KEEP_LAST = 1000          # messages kept in memory / after pruning
PRUNE_AT = 2000           # file lines that trigger a prune rewrite
PRESENCE_TTL = 30         # seconds a person counts as "here"
ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,64}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{1,29}$")
ACCOUNT_PREFIX = "account_"
PBKDF2_ITERATIONS = 100_000   # snappy on a phone, still a real hash
SESSION_TTL = 90 * 24 * 3600  # log in once, stay logged in

LOCK = threading.RLock()  # resolved() re-enters via display_name()
MESSAGES = []             # {id, name, text, ts, fromId, to}, oldest first
NEXT_ID = 1
SUBSCRIBERS = {}          # queue.Queue -> client id (or None) per SSE conn
PRESENCE = {}             # identity id -> {id, name, displayName, lastSeen}
IDENTITIES = {}           # identity id -> {name, displayName, firstSeen, lastSeen}
ACCOUNTS = {}             # username.lower() -> {username, salt, hash, iterations, created, lastLogin, admin}
SESSIONS = {}             # sha256(token) -> {user: username.lower(), expires}


def valid_id(raw):
    return raw if isinstance(raw, str) and ID_RE.match(raw) else None


def clean_base_name(raw):
    """Collapse whitespace, drop control chars and edge '#'s.
    Returns '' if nothing usable; caller enforces length."""
    if not isinstance(raw, str):
        return ""
    raw = "".join(c for c in raw if c >= " " and c != "\x7f")
    return " ".join(raw.split()).strip("#").strip()


def save_json(path, data):
    """Atomic write. Caller must hold LOCK."""
    tmp = path + ".tmp"
    try:
        os.makedirs(DATA_DIR, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False)
        os.replace(tmp, path)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass


def save_identities():
    save_json(IDENTITIES_FILE, IDENTITIES)


def load_identities():
    try:
        with open(IDENTITIES_FILE, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return
    if not isinstance(data, dict):
        return
    for cid, rec in data.items():
        if valid_id(cid) and isinstance(rec, dict) and \
                isinstance(rec.get("displayName"), str):
            IDENTITIES[cid] = {
                "name": str(rec.get("name") or rec["displayName"]),
                "displayName": rec["displayName"],
                "firstSeen": float(rec.get("firstSeen") or time.time()),
                "lastSeen": float(rec.get("lastSeen") or time.time())}


def register_identity(client_id, base):
    """Assign a unique display name for base, numbering duplicates
    case-insensitively (Donald, Donald#2, ...). Re-registering the
    same name is idempotent; if the plain name has freed up since,
    re-saving claims it. Caller must NOT hold LOCK."""
    now = time.time()
    with LOCK:
        taken = {r["displayName"].lower()
                 for cid, r in IDENTITIES.items() if cid != client_id}
        display = base
        if display.lower() in taken:
            n = 2
            while True:
                suffix = f"#{n}"
                cand = base[:MAX_NAME - len(suffix)].rstrip() + suffix
                if cand.lower() not in taken:
                    display = cand
                    break
                n += 1
        rec = IDENTITIES.get(client_id)
        IDENTITIES[client_id] = {
            "name": base, "displayName": display,
            "firstSeen": rec["firstSeen"] if rec else now,
            "lastSeen": now}
        save_identities()
        if client_id in PRESENCE:
            PRESENCE[client_id].update(
                name=display, displayName=display, lastSeen=now)
        return dict(IDENTITIES[client_id])


def display_name(client_id, fallback=""):
    with LOCK:
        rec = IDENTITIES.get(client_id) if client_id else None
    return rec["displayName"] if rec else fallback


def identities_map():
    with LOCK:
        return {cid: r["displayName"] for cid, r in IDENTITIES.items()}


# ---- accounts -------------------------------------------------------
# Home chat, not enterprise: username + password, stored on the host
# as a salted pbkdf2 hash. The host owner can reset anyone by editing
# or deleting accounts.json in data_dir (no email recovery offline).

def account_id(username_lower):
    return ACCOUNT_PREFIX + username_lower


def is_account_id(identity_id):
    return isinstance(identity_id, str) and \
        identity_id.startswith(ACCOUNT_PREFIX)


def hash_password(password, salt_hex, iterations):
    return hashlib.pbkdf2_hmac(
        "sha256", password.encode("utf-8"),
        bytes.fromhex(salt_hex), iterations).hex()


def load_accounts():
    for path, dest in ((ACCOUNTS_FILE, ACCOUNTS),
                       (SESSIONS_FILE, SESSIONS)):
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            continue
        if isinstance(data, dict):
            dest.update({k: v for k, v in data.items()
                         if isinstance(v, dict)})
    # Migration: accounts created before the admin flag existed —
    # the earliest-created account is the admin.
    if ACCOUNTS and not any(r.get("admin") for r in ACCOUNTS.values()):
        first = min(ACCOUNTS,
                    key=lambda k: float(ACCOUNTS[k].get("created") or 0))
        ACCOUNTS[first]["admin"] = True
        with LOCK:
            save_json(ACCOUNTS_FILE, ACCOUNTS)
    now = time.time()
    expired = [t for t, s in SESSIONS.items()
               if float(s.get("expires") or 0) < now]
    for t in expired:
        del SESSIONS[t]
    if expired:
        with LOCK:
            save_json(SESSIONS_FILE, SESSIONS)


def ensure_account_identity(username_lower):
    """Put the account in the name registry under its plain username.
    Legacy guest identities holding that exact display name get
    renumbered (Donald -> Donald#2) so history stays unambiguous. Caller must NOT hold
    LOCK (register_identity takes it)."""
    username = ACCOUNTS[username_lower]["username"]
    aid = account_id(username_lower)
    with LOCK:
        now = time.time()
        rec = IDENTITIES.get(aid)
        IDENTITIES[aid] = {
            "name": username, "displayName": username,
            "firstSeen": rec["firstSeen"] if rec else now,
            "lastSeen": now}
        save_identities()
        clashes = [cid for cid, r in IDENTITIES.items()
                   if cid != aid and
                   r["displayName"].lower() == username_lower]
        bases = {cid: IDENTITIES[cid]["name"] for cid in clashes}
    for cid, base in bases.items():
        register_identity(cid, base)  # now taken -> gets a number


def create_account(username, password):
    """Returns (error, username_lower)."""
    lower = username.lower()
    with LOCK:
        if lower in ACCOUNTS:
            return "that username is taken — try logging in, " \
                   "or pick another", None
        salt = secrets.token_hex(16)
        now = time.time()
        ACCOUNTS[lower] = {
            "username": username, "salt": salt,
            "hash": hash_password(password, salt, PBKDF2_ITERATIONS),
            "iterations": PBKDF2_ITERATIONS, "created": now,
            "lastLogin": now,
            # First account ever registered = admin (host owner).
            "admin": not ACCOUNTS}
        save_json(ACCOUNTS_FILE, ACCOUNTS)
    ensure_account_identity(lower)
    return None, lower


def check_password(username_lower, password):
    rec = ACCOUNTS.get(username_lower)
    if not rec:
        # Hash anyway so unknown users take the same time.
        hash_password(password, "00" * 16, PBKDF2_ITERATIONS)
        return False
    candidate = hash_password(password, rec["salt"],
                              int(rec.get("iterations")
                                  or PBKDF2_ITERATIONS))
    return hmac.compare_digest(candidate, rec["hash"])


def new_session(username_lower):
    token = secrets.token_urlsafe(32)
    with LOCK:
        SESSIONS[hashlib.sha256(token.encode()).hexdigest()] = {
            "user": username_lower, "expires": time.time() + SESSION_TTL}
        save_json(SESSIONS_FILE, SESSIONS)
    return token


def session_user(token):
    """username_lower for a valid token, else None."""
    if not isinstance(token, str) or not token:
        return None
    key = hashlib.sha256(token.encode()).hexdigest()
    with LOCK:
        rec = SESSIONS.get(key)
        if not rec:
            return None
        if float(rec.get("expires") or 0) < time.time():
            del SESSIONS[key]
            save_json(SESSIONS_FILE, SESSIONS)
            return None
        return rec.get("user")


def drop_session(token):
    if not isinstance(token, str) or not token:
        return
    with LOCK:
        if SESSIONS.pop(
                hashlib.sha256(token.encode()).hexdigest(), None):
            save_json(SESSIONS_FILE, SESSIONS)


def authenticated_user(token):
    """username_lower for a valid token whose account still exists."""
    lower = session_user(token)
    return lower if lower and lower in ACCOUNTS else None


def is_admin(lower):
    return bool(lower and ACCOUNTS.get(lower, {}).get("admin"))


def resolved(msg):
    """Copy with name resolved from the registry, so renames update
    how old messages show. Legacy messages keep their stored name."""
    out = dict(msg)
    if msg.get("fromId"):
        out["name"] = display_name(msg["fromId"], msg["name"])
    out["displayName"] = out["name"]
    return out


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


def touch_presence(client_id, name=""):
    if not is_account_id(client_id):
        return
    lower = client_id[len(ACCOUNT_PREFIX):]
    if lower not in ACCOUNTS:
        return
    if client_id not in IDENTITIES:
        ensure_account_identity(lower)
    disp = display_name(client_id, ACCOUNTS[lower]["username"])
    with LOCK:
        PRESENCE[client_id] = {"id": client_id, "name": disp,
                               "displayName": disp,
                               "lastSeen": time.time()}
        if client_id in IDENTITIES:
            IDENTITIES[client_id]["lastSeen"] = time.time()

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
                                 "displayName": name,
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
        out = resolved(msg)
    for q in subs:
        try:
            q.put_nowait(out)
        except queue.Full:
            pass
    return out


def broadcast_clear(scope):
    """Tell connected pages to drop cleared messages from view."""
    with LOCK:
        subs = list(SUBSCRIBERS)
    for q in subs:
        try:
            q.put_nowait({"type": "clear", "scope": scope})
        except queue.Full:
            pass


def rewrite_history_file():
    """Rewrite messages.jsonl from in-memory MESSAGES.
    Caller must hold LOCK."""
    prune_file()


def admin_delete_account(lower):
    """Remove account + sessions. Their messages stay in history
    under their username, re-keyed to a deleted_<name>_<ts> id so a
    later re-registration of the same username does not inherit
    the old private threads. Caller must NOT hold LOCK."""
    aid = account_id(lower)
    username = ACCOUNTS[lower]["username"]
    dead_id = f"deleted_{lower}_{int(time.time())}"[:64]
    with LOCK:
        ACCOUNTS.pop(lower, None)
        save_json(ACCOUNTS_FILE, ACCOUNTS)
        dead = [t for t, rec in SESSIONS.items()
                if rec.get("user") == lower]
        for t in dead:
            del SESSIONS[t]
        if dead:
            save_json(SESSIONS_FILE, SESSIONS)
        PRESENCE.pop(aid, None)
        for m in MESSAGES:
            if m.get("fromId") == aid:
                m["fromId"] = dead_id
            if m.get("to") == aid:
                m["to"] = dead_id
        rewrite_history_file()
        IDENTITIES.pop(aid, None)
        IDENTITIES[dead_id] = {
            "name": username, "displayName": username,
            "firstSeen": time.time(), "lastSeen": time.time()}
        save_identities()


def wipe_all_files():
    for path in (ACCOUNTS_FILE, SESSIONS_FILE, IDENTITIES_FILE,
                 MESSAGES_FILE):
        try:
            os.remove(path)
        except OSError:
            pass


def factory_reset():
    """Wipe accounts, sessions, identities, presence and all
    history — back to first-run state. Next registered account
    becomes admin. Caller must NOT hold LOCK."""
    global NEXT_ID
    with LOCK:
        ACCOUNTS.clear()
        SESSIONS.clear()
        IDENTITIES.clear()
        PRESENCE.clear()
        MESSAGES.clear()
        NEXT_ID = 1
        wipe_all_files()
    broadcast_clear("all")


def check_reset_flag():
    """Host escape hatch: RESET_CHAT file in data_dir at startup
    wipes everything (lost admin password) and is removed."""
    if os.path.exists(RESET_FLAG):
        wipe_all_files()
        try:
            os.remove(RESET_FLAG)
        except OSError:
            pass
        print("RESET_CHAT flag found — chat wiped to first-run state",
              flush=True)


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
#manage{padding:12px 14px;border-bottom:1px solid var(--border);
overflow-y:auto}
.acctrow{display:flex;align-items:center;gap:8px;flex-wrap:wrap;
background:var(--card);border:1px solid var(--border);
border-radius:12px;padding:10px 12px;margin:0 0 8px}
.acctrow .nm{font-weight:700}
.acctrow .meta{color:var(--muted);font-size:.85rem;flex:1;
min-width:140px}
.acctrow button{min-height:40px;padding:6px 12px;font-size:.95rem}
.danger{border-color:#8a3a3a;color:#ff9a9a}
.hidden{display:none!important}
.err{color:#ff7a7a;font-size:.9rem;padding:0 14px}
</style></head><body>
<header><h1>💬 Local Chat</h1>
<button id="managebtn" class="hidden" title="Manage accounts">🛠️ Manage</button>
<button id="changename" title="Your account">👤</button>
<button id="theme" title="Toggle Pip-Boy theme">☢️</button></header>
<div id="about">Local network chat, hosted on this phone — works
fully offline. An account is required: log in or create one
(username + password, stored on this phone) and you're the same
person with the same private chats on every device. The first
account created is the admin. Tap a person's name for a private
chat: only the two of you see it.</div>
<div id="notice" class="hidden" style="padding:8px 14px;
border-bottom:1px solid var(--border);color:var(--accent)"></div>
<div id="namebar" class="hidden">
 <div id="welcome" class="hidden" style="width:100%">
  <p style="margin:0 0 10px">👋 Welcome! Log in or create an
  account to chat.</p>
  <div style="display:flex;gap:8px;flex-wrap:wrap">
   <input id="username" maxlength="30" placeholder="Username"
    autocomplete="username">
   <input id="password" type="password" maxlength="200"
    placeholder="Password" autocomplete="current-password">
  </div>
  <div style="display:flex;gap:8px;flex-wrap:wrap;margin-top:8px">
   <button id="login">Log in</button>
   <button id="register">Create account</button>
  </div>
  <p id="autherr" class="err hidden" style="padding:8px 0 0"></p>
 </div>
 <div id="accountmenu" class="hidden" style="width:100%">
  <p id="whoami" style="margin:0 0 10px"></p>
  <div style="display:flex;gap:8px;flex-wrap:wrap">
   <button id="logout">Log out</button>
   <button id="switchacct">Switch account</button>
   <button id="closemenu">Close</button>
  </div>
 </div>
</div>
<div id="manage" class="hidden">
 <h2 style="margin:0 0 4px;font-size:1.1rem">🛠️ Manage chat</h2>
 <p style="margin:0 0 12px;color:var(--muted);font-size:.9rem">
 You're the admin (first account on this host). Remove accounts,
 reset forgotten passwords, or clear history.</p>
 <div id="acctlist"></div>
 <div class="sect">History</div>
 <div style="display:flex;gap:8px;flex-wrap:wrap">
  <button id="clearpublic" class="danger">Clear public messages</button>
  <button id="clearall" class="danger">Clear everything (incl. private)</button>
 </div>
 <div class="sect">Danger zone</div>
 <button id="factoryreset" class="danger">Factory reset chat</button>
 <p style="color:var(--muted);font-size:.85rem;margin:8px 0 0">
 Wipes ALL accounts and history — back to first-run, next account
 created becomes admin. Lost the admin password? On the host
 phone, inside Debian, create an empty file
 ~/pocket-nomad/data/chat/RESET_CHAT and restart chat (or stop
 chat, delete the contents of ~/pocket-nomad/data/chat/, and start
 it again).</p>
 <p id="manageerr" class="err hidden" style="padding:8px 0 0"></p>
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
// Accounts only — no guest identity. Clear any old guest leftovers.
localStorage.removeItem('chat-id');
localStorage.removeItem('chat-mode');
localStorage.removeItem('chat-name');
localStorage.removeItem('chat-name-base');
let account=null;   // {username, token, isAdmin} when logged in
try{account=JSON.parse(localStorage.getItem('chat-account')||'null');}
catch(e){}
if(!account||!account.username||!account.token)account=null;
let myId=account?'account_'+account.username.toLowerCase():'';
let myName=account?account.username:'';
function authHeaders(extra){
 const h=Object.assign({'Content-Type':'application/json'},extra||{});
 if(account)h['Authorization']='Bearer '+account.token;
 return h;}
let lastId=0;
const seen=new Set(), all=[];
let presence=[];
let view='everyone';           // 'everyone' | 'dms' | partner id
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
function showPanel(which){  // 'welcome'|'menu'|null
 $('namebar').classList.toggle('hidden',!which);
 $('welcome').classList.toggle('hidden',which!=='welcome');
 $('accountmenu').classList.toggle('hidden',which!=='menu');
 if(which==='welcome')$('username').focus();
 if(which==='menu'&&account)
  $('whoami').textContent='Logged in as '+account.username+
   (account.isAdmin?' (admin)':'')+
   ' — same person on every device.';}
function applyAuthState(){
 const loggedIn=!!account;
 $('presence').classList.toggle('hidden',!loggedIn);
 $('tabs').classList.toggle('hidden',!loggedIn);
 $('log').classList.toggle('hidden',!loggedIn);
 $('composer').classList.toggle('hidden',!loggedIn);
 $('managebtn').classList.toggle('hidden',
  !(loggedIn&&account.isAdmin));
 if(!loggedIn){
  $('manage').classList.add('hidden');
  $('threadhead').classList.add('hidden');
  $('dmnote').classList.add('hidden');
  showPanel('welcome');}}
$('changename').onclick=()=>{
 if(!account){showPanel('welcome');return;}
 if(!$('namebar').classList.contains('hidden'))showPanel(null);
 else showPanel('menu');};
$('closemenu').onclick=()=>showPanel(null);
$('switchacct').onclick=()=>showPanel('welcome');
function showNotice(t){const el=$('notice');
 el.textContent=t;el.classList.toggle('hidden',!t);}
function authError(t){const el=$('autherr');
 el.textContent=t;el.classList.toggle('hidden',!t);}
async function doAuth(path){
 const username=$('username').value.trim();
 const password=$('password').value;
 authError('');
 if(!username||!password){authError('Enter a username and password.');
  return;}
 try{
  const r=await fetch(path,{method:'POST',
   headers:{'Content-Type':'application/json'},
   body:JSON.stringify({username:username,password:password})});
  const d=await r.json();
  if(!r.ok)throw new Error(d.error||'failed');
  account={username:d.username,token:d.token,isAdmin:!!d.isAdmin};
  localStorage.setItem('chat-account',JSON.stringify(account));
  $('password').value='';
  showPanel(null);
  switchIdentity();
  showNotice('Welcome, '+d.username+'!'+
   (d.isAdmin?' You are the admin.':''));
  if(d.presence)showPresence(d.presence);
 }catch(e){authError(e.message);}}
$('login').onclick=()=>doAuth('/api/login');
$('register').onclick=()=>doAuth('/api/register');
$('password').addEventListener('keydown',e=>{
 if(e.key==='Enter')$('login').click();});
let stream=null,polling=null;
function stopLive(){
 if(stream){stream.close();stream=null;}
 if(polling){clearInterval(polling);polling=null;}}
function loggedOut(notice){
 account=null;myId='';myName='';
 localStorage.removeItem('chat-account');
 stopLive();
 seen.clear();all.length=0;lastId=0;view='everyone';presence=[];
 $('factoryreset').onclick=async()=>{
 const typed=prompt('FACTORY RESET: this deletes every account '+
  'and all chat history, including private chats. It cannot be '+
  'undone. Type RESET to confirm:');
 if(typed===null)return;
 if(typed!=='RESET'){manageError('Factory reset cancelled — '+
  'you must type RESET exactly.');return;}
 try{await adminCall('/api/admin/factory-reset',{confirm:'RESET'});
  $('manage').classList.add('hidden');
  loggedOut('Chat was factory reset. Create the first account — '+
   'it becomes the admin.');}
 catch(e){manageError(e.message);}};
applyAuthState();
 if(notice)showNotice(notice);}
$('logout').onclick=async()=>{
 try{await fetch('/api/logout',{method:'POST',
  headers:authHeaders(),body:'{}'});}catch(e){}
 showPanel(null);
 loggedOut('Logged out.');};
function switchIdentity(){
 myId=account?'account_'+account.username.toLowerCase():'';
 myName=account?account.username:'';
 seen.clear();all.length=0;lastId=0;view='everyone';
 stopLive();applyAuthState();render();
 fetchSince().catch(()=>startPolling());
 startStream();heartbeat();}
function fmtTime(ts){
 const d=new Date(ts*1000),today=new Date();
 const t=d.toLocaleTimeString([],{hour:'numeric',minute:'2-digit'});
 return d.toDateString()===today.toDateString()?t:
  d.toLocaleDateString([],{month:'short',day:'numeric'})+' '+t;}
function fmtDate(ts){
 if(!ts)return 'never';
 return new Date(ts*1000).toLocaleDateString([],
  {month:'short',day:'numeric',year:'numeric'});}
function isMine(m){return !!m.fromId&&m.fromId===myId;}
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
 if(!account)return;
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
 if(m.type==='clear'){
  for(let i=all.length-1;i>=0;i--)
   if(m.scope==='all'||!all[i].to){seen.delete(all[i].id);
    all.splice(i,1);}
  render();return;}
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
function applyIdentities(map){
 for(const id in map)if(partners[id])partner(id,map[id]);
 all.forEach(m=>{if(m.fromId&&map[m.fromId])m.name=map[m.fromId];});}
async function fetchSince(){
 if(!account)return;
 const r=await fetch('/api/messages?since='+lastId+'&me='+
  encodeURIComponent(myId),{headers:authHeaders()});
 if(r.status===401){
  loggedOut('Your login expired — please log in again.');
  throw new Error('login expired');}
 if(!r.ok)throw new Error('fetch failed');
 const d=await r.json();
 (d.messages||[]).forEach(m=>{
  if(seen.has(m.id))return;
  seen.add(m.id);lastId=Math.max(lastId,m.id);all.push(m);
  if(m.to&&m.fromId&&m.fromId!==myId)partner(m.fromId,m.name);
  if(m.to&&m.to!==myId)partner(m.to);});
 if(d.identities)applyIdentities(d.identities);
 showPresence(d.presence||[]);
 render();}
async function heartbeat(){
 if(!account)return;
 try{const r=await fetch('/api/presence',{method:'POST',
  headers:authHeaders(),
  body:JSON.stringify({id:myId})});
  if(r.status===401){
   loggedOut('Your login expired — please log in again.');return;}
  if(r.ok){const d=await r.json();
   if(d.identities)applyIdentities(d.identities);
   showPresence(d.presence||[]);}}catch(e){}}
function startPolling(){
 if(polling||!account)return;
 polling=setInterval(()=>fetchSince().catch(()=>{}),3000);}
function startStream(){
 if(!account)return;
 try{
  const url='/api/stream?me='+encodeURIComponent(myId)+
   '&token='+encodeURIComponent(account.token);
  const es=new EventSource(url);stream=es;
  es.onmessage=e=>{try{addMsg(JSON.parse(e.data));}catch(err){}};
  es.onerror=()=>{startPolling();};
 }catch(e){startPolling();}}
async function send(){
 const text=$('text').value.trim();
 if(!text)return;
 if(!account){showPanel('welcome');return;}
 $('err').classList.add('hidden');
 const payload={text:text,fromId:myId};
 if(view!=='everyone'&&view!=='dms')payload.to=view;
 try{
  const r=await fetch('/api/messages',{method:'POST',
   headers:authHeaders(),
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
// ---- admin Manage panel ----
function manageError(t){const el=$('manageerr');
 el.textContent=t;el.classList.toggle('hidden',!t);}
async function adminCall(path,body){
 const r=await fetch(path,{method:'POST',headers:authHeaders(),
  body:JSON.stringify(body||{})});
 const d=await r.json();
 if(!r.ok)throw new Error(d.error||'failed');
 return d;}
async function loadAccounts(){
 manageError('');
 const list=$('acctlist');list.textContent='Loading…';
 try{
  const r=await fetch('/api/admin/accounts',{headers:authHeaders()});
  const d=await r.json();
  if(!r.ok)throw new Error(d.error||'failed');
  list.textContent='';
  (d.accounts||[]).forEach(a=>{
   const row=document.createElement('div');row.className='acctrow';
   const nm=document.createElement('span');nm.className='nm';
   nm.textContent=a.username+(a.isAdmin?' (admin)':'');
   row.appendChild(nm);
   const meta=document.createElement('span');meta.className='meta';
   meta.textContent='joined '+fmtDate(a.created)+
    ' · last login '+fmtDate(a.lastLogin)+
    ' · '+a.messages+' messages';
   row.appendChild(meta);
   if(!a.isAdmin){
    const reset=document.createElement('button');
    reset.textContent='Reset password';
    reset.onclick=async()=>{
     const pw=prompt('New password for '+a.username+
      ' (at least 4 characters). They will be logged out '+
      'everywhere and log in with the new one:');
     if(pw===null)return;
     try{await adminCall('/api/admin/reset-password',
       {username:a.username,newPassword:pw});
      showNotice('Password reset for '+a.username+'.');
      loadAccounts();}
     catch(e){manageError(e.message);}};
    row.appendChild(reset);
    const del=document.createElement('button');
    del.className='danger';del.textContent='Delete';
    del.onclick=async()=>{
     if(!confirm('Delete account '+a.username+'? They will be '+
       'logged out and cannot log in. Their messages stay in '+
       'history under their name.'))return;
     try{await adminCall('/api/admin/delete-account',
       {username:a.username});
      showNotice('Deleted account '+a.username+'.');
      loadAccounts();}
     catch(e){manageError(e.message);}};
    row.appendChild(del);}
   list.appendChild(row);});
  if(!(d.accounts||[]).length)list.textContent='No accounts.';
 }catch(e){list.textContent='';manageError(e.message);}}
$('managebtn').onclick=()=>{
 const panel=$('manage');
 const opening=panel.classList.contains('hidden');
 panel.classList.toggle('hidden',!opening);
 if(opening)loadAccounts();};
$('clearpublic').onclick=async()=>{
 if(!confirm('Clear all public messages? Private chats stay.'))
  return;
 try{await adminCall('/api/admin/clear-history',{scope:'public'});
  showNotice('Public messages cleared.');}
 catch(e){manageError(e.message);}};
$('clearall').onclick=async()=>{
 if(!confirm('Clear EVERYTHING, including all private chats? '+
   'This cannot be undone.'))return;
 try{await adminCall('/api/admin/clear-history',{scope:'all'});
  showNotice('All history cleared.');}
 catch(e){manageError(e.message);}};
applyAuthState();
if(account){
 fetchSince().catch(()=>startPolling());
 startStream();heartbeat();}
setInterval(heartbeat,10000);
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

    def token(self, data=None, query=None):
        """Session token: Authorization header, JSON body, or query
        (EventSource cannot set headers, so SSE uses the query)."""
        auth = self.headers.get("Authorization") or ""
        if auth.startswith("Bearer "):
            return auth[7:].strip()
        if isinstance(data, dict) and data.get("token"):
            return data["token"]
        if query and (query.get("token") or [None])[0]:
            return query["token"][0]
        return None

    def require_user(self, token):
        """username_lower or None (caller sends 401)."""
        return authenticated_user(token)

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
            user = self.require_user(self.token(query=query))
            if not user:
                self.send_json(401, {"error": "log in to chat"})
                return
            me = account_id(user)
            claimed = valid_id((query.get("me") or [None])[0])
            if claimed and claimed != me:
                self.send_json(401, {"error": "log in to see your "
                                              "private chats"})
                return
            try:
                since = int((query.get("since") or ["0"])[0])
            except ValueError:
                since = 0
            with LOCK:
                msgs = [m for m in MESSAGES
                        if m["id"] > since and visible_to(m, me)]
            self.send_json(200, {
                "messages": [resolved(m) for m in msgs[-SERVE_LAST:]],
                "presence": presence_list(),
                "identities": identities_map()})
        elif path == "/api/identities":
            if not self.require_user(self.token(query=query)):
                self.send_json(401, {"error": "log in to chat"})
                return
            self.send_json(200, {"identities": identities_map()})
        elif path == "/api/admin/accounts":
            user = self.require_user(self.token(query=query))
            if not user:
                self.send_json(401, {"error": "log in first"})
                return
            if not is_admin(user):
                self.send_json(403, {"error": "admin only"})
                return
            with LOCK:
                counts = {}
                for m in MESSAGES:
                    if m.get("fromId"):
                        counts[m["fromId"]] = \
                            counts.get(m["fromId"], 0) + 1
                accounts = [{
                    "username": rec["username"],
                    "created": rec.get("created"),
                    "lastLogin": rec.get("lastLogin"),
                    "isAdmin": bool(rec.get("admin")),
                    "messages": counts.get(account_id(lower), 0)}
                    for lower, rec in ACCOUNTS.items()]
            accounts.sort(key=lambda a: (not a["isAdmin"],
                                         a["username"].lower()))
            self.send_json(200, {"accounts": accounts})
        elif path == "/api/stream":
            user = self.require_user(self.token(query=query))
            if not user:
                self.send_json(401, {"error": "log in to chat"})
                return
            me = account_id(user)
            claimed = valid_id((query.get("me") or [None])[0])
            if claimed and claimed != me:
                self.send_json(401, {"error": "log in first"})
                return
            self.stream(me)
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
            user = self.require_user(self.token(data))
            if not user:
                self.send_json(401, {"error": "log in to chat — "
                                              "accounts only, no guests"})
                return
            from_id = account_id(user)
            if data.get("fromId") not in (None, from_id):
                self.send_json(401, {"error": "log in to post as "
                                              "that account"})
                return
            text = data.get("text")
            text = text.strip() if isinstance(text, str) else ""
            to = data.get("to")
            if to is not None:
                if not valid_id(to):
                    self.send_json(400, {"error": "invalid recipient id"})
                    return
                if to == from_id:
                    self.send_json(400, {
                        "error": "you can't private-message yourself"})
                    return
            if not text:
                self.send_json(400, {"error": "message is empty"})
                return
            if len(text) > MAX_TEXT:
                self.send_json(400, {
                    "error": f"message too long (max {MAX_TEXT} characters)"})
                return
            touch_presence(from_id)
            name = display_name(from_id, ACCOUNTS[user]["username"])
            self.send_json(201, {"message": add_message(
                name, text, from_id, to)})
        elif path == "/api/presence":
            data = self.read_json() or {}
            user = self.require_user(self.token(data))
            if not user:
                self.send_json(401, {"error": "log in to chat"})
                return
            touch_presence(account_id(user))
            self.send_json(200, {"presence": presence_list(),
                                 "identities": identities_map()})
        elif path in ("/api/register", "/api/login"):
            data = self.read_json()
            if data is None:
                self.send_json(400, {"error": "invalid request"})
                return
            username = data.get("username")
            password = data.get("password")
            username = username.strip() if isinstance(username, str) \
                else ""
            password = password if isinstance(password, str) else ""
            if not USERNAME_RE.match(username):
                self.send_json(400, {"error": "username must be 2-30 "
                    "letters, numbers, - or _, starting with a letter "
                    "or number"})
                return
            if not 4 <= len(password) <= 200:
                self.send_json(400, {"error": "password must be at "
                                              "least 4 characters"})
                return
            if path == "/api/register":
                error, lower = create_account(username, password)
                if error:
                    self.send_json(409, {"error": error})
                    return
            else:
                lower = username.lower()
                if not check_password(lower, password):
                    self.send_json(401, {"error": "wrong username or "
                                                  "password"})
                    return
                ensure_account_identity(lower)
                with LOCK:
                    ACCOUNTS[lower]["lastLogin"] = time.time()
                    save_json(ACCOUNTS_FILE, ACCOUNTS)
            token = new_session(lower)
            touch_presence(account_id(lower))
            self.send_json(200, {
                "username": ACCOUNTS[lower]["username"],
                "id": account_id(lower), "token": token,
                "isAdmin": is_admin(lower),
                "presence": presence_list(),
                "identities": identities_map()})
        elif path == "/api/logout":
            data = self.read_json() or {}
            drop_session(self.token(data))
            self.send_json(200, {"ok": True})
        elif path.startswith("/api/admin/"):
            self.do_admin(path)
        else:
            self.send_error(404)

    def do_admin(self, path):
        data = self.read_json() or {}
        user = self.require_user(self.token(data))
        if not user:
            self.send_json(401, {"error": "log in first"})
            return
        if not is_admin(user):
            self.send_json(403, {"error": "admin only"})
            return
        if path == "/api/admin/delete-account":
            username = data.get("username")
            lower = username.strip().lower() \
                if isinstance(username, str) else ""
            if lower not in ACCOUNTS:
                self.send_json(404, {"error": "no such account"})
                return
            if lower == user or is_admin(lower):
                self.send_json(400, {"error": "the admin account "
                                              "cannot be deleted"})
                return
            admin_delete_account(lower)
            self.send_json(200, {"ok": True})
        elif path == "/api/admin/reset-password":
            username = data.get("username")
            lower = username.strip().lower() \
                if isinstance(username, str) else ""
            new_pw = data.get("newPassword")
            new_pw = new_pw if isinstance(new_pw, str) else ""
            if lower not in ACCOUNTS:
                self.send_json(404, {"error": "no such account"})
                return
            if not 4 <= len(new_pw) <= 200:
                self.send_json(400, {"error": "password must be at "
                                              "least 4 characters"})
                return
            salt = secrets.token_hex(16)
            with LOCK:
                ACCOUNTS[lower].update(
                    salt=salt,
                    hash=hash_password(new_pw, salt, PBKDF2_ITERATIONS),
                    iterations=PBKDF2_ITERATIONS)
                save_json(ACCOUNTS_FILE, ACCOUNTS)
                dead = [t for t, rec in SESSIONS.items()
                        if rec.get("user") == lower]
                for t in dead:
                    del SESSIONS[t]
                if dead:
                    save_json(SESSIONS_FILE, SESSIONS)
            self.send_json(200, {"ok": True})
        elif path == "/api/admin/factory-reset":
            if data.get("confirm") != "RESET":
                self.send_json(400, {"error": "type RESET to confirm "
                                              "factory reset"})
                return
            factory_reset()
            self.send_json(200, {"ok": True})
        elif path == "/api/admin/clear-history":
            scope = data.get("scope")
            if scope not in ("public", "all"):
                self.send_json(400, {"error": "scope must be "
                                              "'public' or 'all'"})
                return
            with LOCK:
                if scope == "all":
                    MESSAGES.clear()
                else:
                    MESSAGES[:] = [m for m in MESSAGES if m.get("to")]
                rewrite_history_file()
            broadcast_clear(scope)
            self.send_json(200, {"ok": True, "scope": scope})
        else:
            self.send_error(404)


if __name__ == "__main__":
    os.makedirs(DATA_DIR, exist_ok=True)
    check_reset_flag()
    load_identities()
    load_accounts()
    for lower in list(ACCOUNTS):
        ensure_account_identity(lower)
    load_history()
    ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
