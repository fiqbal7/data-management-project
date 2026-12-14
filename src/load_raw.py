"""STEP 2 - Store the raw data in Neo4j.

Reads ONLY the saved files in data/raw/ (no API calls) and loads them into Neo4j with the
graph model described in schema/README.md. Values are stored as delivered by the sources
(e.g. Airbnb price stays the text "$1,234.00"); cleaning happens in STEP 4.
The only changes made here:
  - privacy: Airbnb columns that identify people are dropped and host_id is replaced by a
    salted hash (see config.AIRBNB_PERSONAL_COLUMNS), so no personal data enters the DBMS;
  - empty strings become missing properties, coordinates become Neo4j WGS84 points;
  - Wikidata rows of the same item (one per coordinate) are grouped into one :Landmark.

Usage (from the repository root, Neo4j running, .env filled in):
    python -m src.load_raw            # load / update (idempotent: MERGE on node keys)
    python -m src.load_raw --reset    # first delete every node of this project, then load
"""
from __future__ import annotations

import argparse
import csv
import gzip
import hashlib
import hmac
import json
import re
import sys
from collections import defaultdict

from src import config as C
from src.db import get_driver, run_cypher_file

BATCH = 2000
PROJECT_LABELS = ["Listing", "Host", "Neighbourhood", "NIL", "MetroStop", "MetroRoute", "Landmark", "Dataset",
                  "Station"]  # Station: created by src.load_clean (STEP 4)


# --------------------------------------------------------------------- helpers
def read_json(name: str):
    return json.loads((C.RAW / name).read_text(encoding="utf-8"))


def blank_to_none(d: dict) -> dict:
    return {k: (None if v == "" else v) for k, v in d.items()}


def hash_host(host_id: str) -> str:
    return hmac.new(C.HOST_ID_SALT.encode(), host_id.encode(), hashlib.sha256).hexdigest()[:16]


def write(driver, query: str, rows: list[dict], **params) -> None:
    for i in range(0, len(rows), BATCH):
        driver.execute_query(query, rows=rows[i:i + BATCH], database_=C.NEO4J_DATABASE, **params)


def count(driver, query: str, **params) -> int:
    return driver.execute_query(query, database_=C.NEO4J_DATABASE, **params).records[0][0]


# ------------------------------------------------------------------- reset
def reset(driver) -> None:
    """Delete only this project's nodes, in chunks (works on any Neo4j 5.x version)."""
    where = " OR ".join(f"n:{l}" for l in PROJECT_LABELS)
    total = 0
    while n := count(driver, f"MATCH (n) WHERE {where} WITH n LIMIT 10000 DETACH DELETE n RETURN count(*)"):
        total += n
    print(f"[reset]   deleted {total} nodes")


# ------------------------------------------------------- Inside Airbnb areas
def load_neighbourhoods(driver) -> int:
    rows = [{"name": f["properties"]["neighbourhood"],
             "group": f["properties"].get("neighbourhood_group"),
             "geometry": json.dumps(f["geometry"])}
            for f in read_json("airbnb_neighbourhoods.geojson")["features"]]
    write(driver, """
        UNWIND $rows AS r
        MERGE (n:Neighbourhood {name: r.name})
        SET n.neighbourhood_group = r.group, n.geometry_geojson = r.geometry, n.source = 'Inside Airbnb'
    """, rows)
    return len(rows)


# ------------------------------------------------------------ Airbnb listings
def load_listings(driver) -> dict:
    if not C.HOST_ID_SALT:
        raise SystemExit("HOST_ID_SALT is not set in .env (any private random string).")
    rows, ids = [], set()
    with gzip.open(C.RAW / "airbnb_listings.csv.gz", "rt", encoding="utf-8", newline="") as f:
        for raw in csv.DictReader(f):
            r = blank_to_none(raw)
            for col in C.AIRBNB_PERSONAL_COLUMNS:
                r.pop(col, None)
            host_id = r.pop("host_id")
            host = {col: r.pop(col) for col in C.AIRBNB_HOST_COLUMNS}
            lid = int(r.pop("id"))
            ids.add(lid)
            r["latitude"], r["longitude"] = float(r["latitude"]), float(r["longitude"])
            rows.append({"listing_id": lid, "props": r, "host": host,
                         "host_hash": hash_host(host_id) if host_id else None,
                         "neighbourhood": r.get("neighbourhood_cleansed")})
    write(driver, """
        UNWIND $rows AS r
        MERGE (l:Listing {listing_id: r.listing_id})
        SET l = r.props, l.listing_id = r.listing_id,
            l.location = point({latitude: r.props.latitude, longitude: r.props.longitude})
        FOREACH (_ IN CASE WHEN r.host_hash IS NULL THEN [] ELSE [1] END |
            MERGE (h:Host {host_hash: r.host_hash})
            SET h += r.host
            MERGE (h)-[:HOSTS]->(l))
        WITH l, r
        OPTIONAL MATCH (nb:Neighbourhood {name: r.neighbourhood})
        FOREACH (_ IN CASE WHEN nb IS NULL THEN [] ELSE [1] END | MERGE (l)-[:IN_NEIGHBOURHOOD]->(nb))
    """, rows)
    return {"rows": len(rows), "unique": len(ids),
            "hosts": len({r["host_hash"] for r in rows if r["host_hash"]}),
            "with_neighbourhood": sum(1 for r in rows if r["neighbourhood"])}


# ---------------------------------------------------------- Comune: NIL areas
def load_nil(driver) -> int:
    rows = []
    for f in read_json("comune_nil_boundaries.geojson")["features"]:
        p = f["properties"]
        rows.append({"nil_id": p["ID_NIL"], "name": p["NIL"], "valid_from": p.get("Valido_dal"),
                     "valid_to": p.get("Valido_al"), "plan": p.get("Fonte"),
                     "shape_area": p.get("Shape_Area"), "shape_length": p.get("Shape_Length"),
                     "objectid": p.get("OBJECTID"), "geometry_geojson": json.dumps(f["geometry"])})
    write(driver, """
        UNWIND $rows AS r
        MERGE (n:NIL {nil_id: r.nil_id})
        SET n += r, n.source = 'Comune di Milano'
    """, rows)
    return len(rows)


# ------------------------------------------------------------ Comune: metro
def load_metro(driver) -> dict:
    stops = [{"stop_id": s["id_amat"], "name": s["nome"], "lines": s["linee"],
              "lat": s["LAT_Y_4326"], "lon": s["LONG_X_4326"]}
             for s in read_json("comune_metro_stops.json")]
    write(driver, """
        UNWIND $rows AS r
        MERGE (s:MetroStop {stop_id: r.stop_id})
        SET s.name = r.name, s.lines = r.lines, s.source = 'Comune di Milano',
            s.location = point({latitude: r.lat, longitude: r.lon})
    """, stops)

    routes = [{"route_id": r["percorso"], "line": r["linea"], "mode": r["mezzo"], "name": r["nome"],
               "length_km": r["lung_km"], "n_stops": r["num_ferm"],
               "lat": r["LAT_Y_4326_CENTROID"], "lon": r["LONG_X_4326_CENTROID"]}
              for r in read_json("comune_metro_routes.json")]
    write(driver, """
        UNWIND $rows AS r
        MERGE (m:MetroRoute {route_id: r.route_id})
        SET m.line = r.line, m.mode = r.mode, m.name = r.name, m.length_km = r.length_km,
            m.n_stops = r.n_stops, m.source = 'Comune di Milano',
            m.centroid = point({latitude: r.lat, longitude: r.lon})
    """, routes)

    comp = [{"route_id": c["percorso"], "seq": c["num"], "stop_id": c["id_ferm"]}
            for c in read_json("comune_metro_route_stops.json")]
    write(driver, """
        UNWIND $rows AS r
        MATCH (m:MetroRoute {route_id: r.route_id})
        MATCH (s:MetroStop {stop_id: r.stop_id})
        MERGE (m)-[h:HAS_STOP {seq: r.seq}]->(s)
    """, comp)
    stop_ids, route_ids = {s["stop_id"] for s in stops}, {r["route_id"] for r in routes}
    return {"stops": len(stops), "routes": len(routes), "composition": len(comp),
            "composition_linkable": sum(1 for c in comp if c["stop_id"] in stop_ids and c["route_id"] in route_ids)}


# ---------------------------------------------------------------- Wikidata
POINT_RE = re.compile(r"Point\(\s*([-\d.eE]+)\s+([-\d.eE]+)\s*\)")


def load_landmarks(driver) -> dict:
    items: dict[str, dict] = {}
    coords = defaultdict(list)
    bindings = read_json("wikidata_landmarks.json")["results"]["bindings"]
    for b in bindings:
        qid = b["item"]["value"].rsplit("/", 1)[-1]
        m = POINT_RE.fullmatch(b["coord"]["value"].strip())
        if m:  # WKT order is (longitude latitude)
            coords[qid].append({"lon": float(m[1]), "lat": float(m[2])})
        items.setdefault(qid, {
            "qid": qid, "uri": b["item"]["value"], "name": b["itemLabel"]["value"],
            "name_lang": b["itemLabel"].get("xml:lang"), "sitelinks": int(b["sitelinks"]["value"]),
            "types": [t for t in b.get("types", {}).get("value", "").split("|") if t]})
    rows = [{**it, "coords": coords[q]} for q, it in items.items()]
    write(driver, """
        UNWIND $rows AS r
        MERGE (l:Landmark {qid: r.qid})
        SET l.uri = r.uri, l.name = r.name, l.name_lang = r.name_lang, l.sitelinks = r.sitelinks,
            l.types = r.types, l.n_coordinates = size(r.coords), l.source = 'Wikidata',
            l.locations = [c IN r.coords | point({latitude: c.lat, longitude: c.lon})],
            l.location = CASE WHEN size(r.coords) > 0
                              THEN point({latitude: r.coords[0].lat, longitude: r.coords[0].lon}) END
    """, rows)
    return {"rows": len(bindings), "unique": len(rows)}


# -------------------------------------------------------- provenance nodes
def load_datasets(driver) -> None:
    manifest = read_json("manifest.json")
    rows = [{"file": f, "props": {k: v for k, v in m.items() if not isinstance(v, (dict, list))}}
            for f, m in manifest.items()]
    write(driver, "UNWIND $rows AS r MERGE (d:Dataset {file: r.file}) SET d += r.props", rows)


# ------------------------------------------------------------------ checks
def check(driver, expected: dict[str, int]) -> bool:
    print(f"\n{'check':<44}{'expected':>10}{'in Neo4j':>10}")
    ok = True
    for label, exp in expected.items():
        q = (f"MATCH ()-[r:{label[2:]}]->() RETURN count(r)" if label.startswith("->")
             else f"MATCH (n:{label}) RETURN count(n)")
        got = count(driver, q)
        flag = "" if got == exp else "  <-- MISMATCH"
        ok &= got == exp
        print(f"{label:<44}{exp:>10}{got:>10}{flag}")
    leaked = count(driver, "MATCH (n:Listing|Host) UNWIND keys(n) AS k WITH k WHERE k IN $cols RETURN count(*)",
                   cols=C.AIRBNB_PERSONAL_COLUMNS + ["host_id", "id"])
    print(f"{'personal-data properties in Neo4j':<44}{0:>10}{leaked:>10}{'' if leaked == 0 else '  <-- MISMATCH'}")
    return ok and leaked == 0


# -------------------------------------------------------------------- main
def main(do_reset: bool) -> None:
    driver = get_driver()
    try:
        if do_reset:
            reset(driver)
        run_cypher_file(driver, C.SCHEMA / "schema.cypher")
        print("[schema]  constraints and indexes created")
        nb = load_neighbourhoods(driver);  print(f"[airbnb]  {nb} neighbourhoods")
        li = load_listings(driver);        print(f"[airbnb]  {li['rows']} listings, {li['hosts']} hosts")
        nil = load_nil(driver);            print(f"[comune]  {nil} NIL areas")
        me = load_metro(driver);           print(f"[comune]  {me['stops']} metro stops, {me['routes']} routes, "
                                                 f"{me['composition']} route-stop rows")
        lm = load_landmarks(driver);       print(f"[wikidata] {lm['rows']} rows -> {lm['unique']} landmarks")
        load_datasets(driver)

        ok = check(driver, {
            "Neighbourhood": nb, "Listing": li["unique"], "Host": li["hosts"], "NIL": nil,
            "MetroStop": me["stops"], "MetroRoute": me["routes"], "Landmark": lm["unique"],
            "Dataset": len(read_json("manifest.json")),
            "->HOSTS": li["unique"],
            "->IN_NEIGHBOURHOOD": li["with_neighbourhood"],
            "->HAS_STOP": me["composition_linkable"],
        })
        if me["composition_linkable"] < me["composition"]:
            print(f"note: {me['composition'] - me['composition_linkable']} route-stop rows refer to a stop or "
                  f"route that is not in the source tables (not loaded)")
    finally:
        driver.close()
    if not ok:
        sys.exit("Some checks failed.")
    print("\nAll checks passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Load the raw data into Neo4j (STEP 2)")
    parser.add_argument("--reset", action="store_true", help="delete this project's nodes first")
    main(parser.parse_args().reset)
