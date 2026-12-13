#!/usr/bin/env python3
"""Download openFDA drug labels and ingest them into a SQLite FTS5 db.

Usage: ingest.py <data_dir> <scope>   scope: otc | all
Resumable: parts already downloaded are kept; ingest rebuilds the db.
"""
import json
import os
import sqlite3
import sys
import urllib.request
import zipfile

DATA_DIR = sys.argv[1]
SCOPE = sys.argv[2] if len(sys.argv) > 2 else "otc"
PARTS_DIR = os.path.join(DATA_DIR, "parts")
DB_PATH = os.path.join(DATA_DIR, "drugs.db")
os.makedirs(PARTS_DIR, exist_ok=True)


def first(record, *keys):
    for key in keys:
        value = record.get(key)
        if isinstance(value, list) and value:
            return " ".join(str(v) for v in value)
        if isinstance(value, str) and value:
            return value
    return ""


def main():
    print("==> Fetching openFDA download manifest...", flush=True)
    with urllib.request.urlopen("https://api.fda.gov/download.json", timeout=60) as r:
        manifest = json.load(r)
    partitions = manifest["results"]["drug"]["label"]["partitions"]
    print(f"    {len(partitions)} parts, scope={SCOPE}", flush=True)

    part_files = []
    for i, part in enumerate(partitions, 1):
        name = os.path.basename(part["file"])
        dest = os.path.join(PARTS_DIR, name)
        if os.path.exists(dest) and os.path.getsize(dest) > 1_000_000:
            print(f"==> Part {i}/{len(partitions)} already downloaded, skipping.", flush=True)
        else:
            print(f"==> Downloading part {i}/{len(partitions)} ({part.get('size_mb', '?')} MB)...", flush=True)
            urllib.request.urlretrieve(part["file"], dest + ".part")
            os.rename(dest + ".part", dest)
        part_files.append(dest)

    print("==> Building search database (takes a while)...", flush=True)
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
    db = sqlite3.connect(DB_PATH)
    db.execute("""CREATE TABLE drugs (
        id INTEGER PRIMARY KEY, brand TEXT, generic TEXT, product_type TEXT,
        purpose TEXT, indications TEXT, dosage TEXT, warnings TEXT,
        active_ingredient TEXT, manufacturer TEXT)""")
    db.execute("""CREATE VIRTUAL TABLE drugs_fts USING fts5(
        brand, generic, purpose, indications, active_ingredient,
        content=drugs, content_rowid=id)""")

    kept = 0
    for i, path in enumerate(part_files, 1):
        with zipfile.ZipFile(path) as z:
            inner = [n for n in z.namelist() if n.endswith(".json")][0]
            with z.open(inner) as f:
                records = json.load(f)["results"]
        rows = []
        for rec in records:
            openfda = rec.get("openfda", {})
            product_type = first(openfda, "product_type")
            if SCOPE == "otc" and "OTC" not in product_type.upper():
                continue
            brand = first(openfda, "brand_name")
            generic = first(openfda, "generic_name")
            if not brand and not generic:
                continue
            rows.append((
                brand, generic, product_type,
                first(rec, "purpose"),
                first(rec, "indications_and_usage"),
                first(rec, "dosage_and_administration"),
                first(rec, "warnings", "warnings_and_cautions", "boxed_warning"),
                first(rec, "active_ingredient"),
                first(openfda, "manufacturer_name"),
            ))
        db.executemany(
            "INSERT INTO drugs (brand,generic,product_type,purpose,indications,"
            "dosage,warnings,active_ingredient,manufacturer) VALUES (?,?,?,?,?,?,?,?,?)",
            rows)
        db.commit()
        kept += len(rows)
        print(f"    part {i}/{len(part_files)} ingested ({kept} labels kept so far)", flush=True)

    db.execute("INSERT INTO drugs_fts(drugs_fts) VALUES('rebuild')")
    db.commit()
    db.close()
    print(f"==> Drug database ready: {kept} labels.", flush=True)


if __name__ == "__main__":
    main()
