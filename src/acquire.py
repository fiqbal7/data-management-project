"""STEP 2 - Data acquisition.

Downloads the three sources into data/raw/ WITHOUT modifying them, and writes
data/raw/manifest.json with, for every file: source, method, URL or query,
licence, retrieval time (UTC), number of records, size and SHA-256 hash.
All later steps read only these saved files, so nobody needs to call the APIs again.

Usage (from the repository root):
    python -m src.acquire            # download only the files that are missing
    python -m src.acquire --force    # download everything again

Sources
  1. Inside Airbnb Milan      direct download         CSV.gz, GeoJSON
  2. Comune di Milano         CKAN REST API           JSON (datastore_search), GeoJSON
  3. Wikidata                 SPARQL query            SPARQL-results JSON
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import json
import time
from datetime import datetime, timezone

import requests

from src import config as C

SESSION = requests.Session()
SESSION.headers.update(C.HTTP_HEADERS)


# --------------------------------------------------------------------- helpers
def get(url: str, params: dict | None = None, headers: dict | None = None, retries: int = 4) -> requests.Response:
    """HTTP GET with retries and exponential back-off (2, 4, 8 s) for temporary errors."""
    for attempt in range(1, retries + 1):
        try:
            r = SESSION.get(url, params=params, headers=headers, timeout=120)
            if r.status_code == 200:
                return r
            print(f"    HTTP {r.status_code} (attempt {attempt}/{retries})")
        except requests.RequestException as e:
            print(f"    {type(e).__name__} (attempt {attempt}/{retries})")
        time.sleep(2 ** attempt)
    raise RuntimeError(f"Could not download {url}")


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def now_utc() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ------------------------------------------------------ source 1: Inside Airbnb
def fetch_airbnb(manifest: dict, force: bool) -> None:
    for fname, url in C.AIRBNB_FILES.items():
        out = C.RAW / fname
        if out.exists() and not force:
            print(f"[skip]    {fname} (already downloaded)")
            continue
        print(f"[airbnb]  {fname}")
        out.write_bytes(get(url).content)
        if fname.endswith(".csv.gz"):   # csv module handles line breaks inside quoted descriptions
            with gzip.open(out, "rt", encoding="utf-8", newline="") as f:
                n = sum(1 for _ in csv.reader(f)) - 1
        else:
            n = len(json.loads(out.read_text(encoding="utf-8"))["features"])
        manifest[fname] = {"source": "Inside Airbnb", "method": "direct download", "url": url,
                           "snapshot": C.AIRBNB_SNAPSHOT, "licence": "CC BY 4.0",
                           "records": n, "retrieved_utc": now_utc()}


# ------------------------------------------------- source 2: Comune di Milano
def ckan(action: str, **params) -> dict:
    """Call a CKAN API action and return its 'result' part."""
    body = get(f"{C.CKAN_API}/{action}", params=params).json()
    if not body.get("success"):
        raise RuntimeError(f"CKAN {action} failed: {body.get('error')}")
    return body["result"]


def datastore_all(resource_id: str, page_size: int = 1000) -> tuple[list[dict], list[dict]]:
    """Read every record of a datastore table, page by page. Returns (records, fields)."""
    records, offset = [], 0
    while True:
        res = ckan("datastore_search", resource_id=resource_id, limit=page_size, offset=offset)
        records += res["records"]
        offset += page_size
        if offset >= res["total"]:
            assert len(records) == res["total"], "incomplete download"
            return records, res["fields"]


def fetch_comune(manifest: dict, force: bool) -> None:
    for stem, (dataset_id, mode) in C.COMUNE_DATASETS.items():
        ext = "geojson" if mode == "geojson" else "json"
        out = C.RAW / f"comune_{stem}.{ext}"
        if out.exists() and not force:
            print(f"[skip]    {out.name} (already downloaded)")
            continue
        print(f"[comune]  {out.name}  <- {dataset_id}")
        pkg = ckan("package_show", id=dataset_id)                 # dataset metadata + resource list
        meta = {"source": "Comune di Milano", "dataset_id": dataset_id, "title": pkg["title"],
                "licence": pkg.get("license_title"), "dataset_modified": pkg.get("metadata_modified"),
                "retrieved_utc": now_utc()}
        if mode == "datastore":
            res = next(r for r in pkg["resources"] if r.get("datastore_active"))
            records, fields = datastore_all(res["id"])
            out.write_text(json.dumps(records, ensure_ascii=False, indent=1), encoding="utf-8")
            meta.update(method="CKAN package_show + datastore_search (paged)", resource_id=res["id"],
                        url=f"{C.CKAN_API}/datastore_search?resource_id={res['id']}",
                        fields=[f["id"] for f in fields if f["id"] != "_id"], records=len(records))
        else:  # polygons are only available as a GeoJSON file linked from package_show
            res = next(r for r in pkg["resources"] if r["format"].lower() == "geojson")
            out.write_bytes(get(res["url"]).content)
            meta.update(method="CKAN package_show + GeoJSON download", resource_id=res["id"], url=res["url"],
                        records=len(json.loads(out.read_text(encoding="utf-8"))["features"]))
        manifest[out.name] = meta


# ------------------------------------------------------------ source 3: Wikidata
def fetch_wikidata(manifest: dict, force: bool) -> None:
    out = C.RAW / "wikidata_landmarks.json"
    if out.exists() and not force:
        print(f"[skip]    {out.name} (already downloaded)")
        return
    print(f"[wikidata] {out.name}")
    r = get(C.WIKIDATA_ENDPOINT, params={"query": C.WIKIDATA_QUERY},
            headers={"Accept": "application/sparql-results+json"})
    out.write_bytes(r.content)
    manifest[out.name] = {"source": "Wikidata", "method": "SPARQL query", "url": C.WIKIDATA_ENDPOINT,
                          "query": C.WIKIDATA_QUERY.strip(), "licence": "CC0",
                          "records": len(r.json()["results"]["bindings"]), "retrieved_utc": now_utc()}


# ------------------------------------------------------------------------ main
def main(force: bool = False) -> None:
    manifest_path = C.RAW / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}

    fetch_airbnb(manifest, force)
    fetch_comune(manifest, force)
    fetch_wikidata(manifest, force)

    for fname, meta in manifest.items():          # integrity information for every file
        path = C.RAW / fname
        if path.exists():
            meta["bytes"] = path.stat().st_size
            meta["sha256"] = sha256(path)
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"\n{'file':<34}{'records':>9}{'MB':>8}")
    for fname, meta in manifest.items():
        print(f"{fname:<34}{str(meta.get('records', '-')):>9}{meta['bytes'] / 1e6:>8.2f}")
    print(f"\nManifest: {manifest_path}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Download the raw data (STEP 2)")
    parser.add_argument("--force", action="store_true", help="download again even if files exist")
    main(parser.parse_args().force)
