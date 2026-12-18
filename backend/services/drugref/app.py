#!/usr/bin/env python3
"""Offline FDA drug-label search. Usage: app.py <port> <data_dir>"""
import html
import os
import sqlite3
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

PORT = int(sys.argv[1])
DB_PATH = os.path.join(sys.argv[2], "drugs.db")

BANNER = ("<div style='background:#7c2d12;color:#fff;padding:10px 14px;border-radius:8px'>"
          "<b>Informational only — not medical advice.</b> These are FDA label texts "
          "(openFDA, CC0). Not a drug-interaction checker. In an emergency, call 911 "
          "or Poison Control 1-800-222-1222.</div>")

PAGE = """<!DOCTYPE html><html><head><meta charset=utf-8>
<meta name=viewport content='width=device-width,initial-scale=1'>
<title>Drug Reference</title>
<style>body{{font-family:system-ui,sans-serif;margin:0 auto;max-width:760px;padding:14px;background:#111;color:#eee}}
a{{color:#7dd3fc}}input{{width:100%;font-size:17px;padding:12px;border-radius:10px;border:1px solid #444;background:#262626;color:#eee;box-sizing:border-box}}
.card{{background:#1e1e1e;border:1px solid #333;border-radius:12px;padding:12px 14px;margin:10px 0}}
.small{{color:#aaa;font-size:13px}}h3{{margin:4px 0}}pre{{white-space:pre-wrap;font-family:inherit}}</style>
</head><body><h2>Drug Reference</h2>{banner}
<p class=small>Search by drug name (ibuprofen) or by symptom/situation (fever, burn, diarrhea).</p>
<form action=/search><input name=q value="{q}" placeholder="Search FDA drug labels…" autofocus></form>
{body}</body></html>"""


def query_db(sql, params):
    db = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    try:
        return db.execute(sql, params).fetchall()
    finally:
        db.close()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def send_html(self, body, q=""):
        data = PAGE.format(banner=BANNER, q=html.escape(q, quote=True), body=body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)
        if not os.path.exists(DB_PATH):
            self.send_html("<p>Drug database not downloaded yet — install from the dashboard.</p>")
            return
        if parsed.path == "/drug":
            rows = query_db("SELECT * FROM drugs WHERE id=?", (params.get("id", ["0"])[0],))
            if not rows:
                self.send_html("<p>Not found.</p>")
                return
            r = rows[0]
            body = f"<div class=card><h3>{html.escape(r['brand'] or r['generic'])}</h3>"
            body += f"<div class=small>{html.escape(r['generic'])} · {html.escape(r['product_type'])} · {html.escape(r['manufacturer'])}</div>"
            for label, key in [("Purpose", "purpose"), ("Uses / indications", "indications"),
                               ("Dosage", "dosage"), ("Active ingredient", "active_ingredient"),
                               ("Warnings", "warnings")]:
                if r[key]:
                    body += f"<h4>{label}</h4><pre>{html.escape(r[key][:6000])}</pre>"
            body += "</div><p><a href='/'>← New search</a></p>"
            self.send_html(body)
            return
        q = params.get("q", [""])[0].strip()
        if parsed.path == "/search" and q:
            terms = " ".join(f'"{t}"*' for t in q.replace('"', " ").split() if t)
            try:
                rows = query_db(
                    """SELECT d.id, d.brand, d.generic, d.product_type,
                              substr(d.indications,1,220) AS snip
                       FROM drugs_fts f JOIN drugs d ON d.id=f.rowid
                       WHERE drugs_fts MATCH ? ORDER BY rank LIMIT 50""", (terms,))
            except sqlite3.Error:
                rows = []
            if not rows:
                self.send_html(f"<p>No labels matched “{html.escape(q)}”.</p>", q)
                return
            body = f"<p class=small>{len(rows)} result(s) for “{html.escape(q)}”</p>"
            for r in rows:
                body += (f"<div class=card><h3><a href='/drug?id={r['id']}'>"
                         f"{html.escape(r['brand'] or r['generic'])}</a></h3>"
                         f"<div class=small>{html.escape(r['generic'])} · {html.escape(r['product_type'])}</div>"
                         f"<div>{html.escape(r['snip'] or '')}…</div></div>")
            self.send_html(body, q)
            return
        count = query_db("SELECT COUNT(*) AS c FROM drugs", ())[0]["c"]
        self.send_html(f"<p class=small>{count:,} FDA labels on this device, fully offline.</p>")


HOST = sys.argv[3] if len(sys.argv) > 3 else "127.0.0.1"
ThreadingHTTPServer((HOST, PORT), Handler).serve_forever()
