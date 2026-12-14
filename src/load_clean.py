"""STEP 4 - Store the cleaning results in Neo4j.

Reads data/processed/ (written by `python -m src.clean`) and adds the cleaned values to the graph
loaded by `python -m src.load_raw`. Raw properties are never overwritten, so the data can be
compared before and after cleaning (STEP 5, quality):
  :Listing   + price_eur, price_per_guest, is_entire_home, is_short_term, price_valid,
               is_duplicate, duplicate_of, in_analysis, exclusion_reason
  :Station   new node: one per physical station (interchanges merged), with lines and location
  (:MetroStop)-[:AT_STATION]->(:Station)
  :Landmark  + category, in_analysis, exclusion_reason, location_clean, coord_spread_m

Usage (from the repository root, Neo4j running, after src.load_raw and src.clean):
    python -m src.load_clean
"""
from __future__ import annotations

import json
import sys

import pandas as pd

from src import config as C
from src.clean import PROCESSED
from src.db import get_driver, run_cypher_file
from src.load_raw import count, write


def none_if_na(v):
    return None if pd.isna(v) else v


def load_listings(driver) -> pd.DataFrame:
    df = pd.read_csv(PROCESSED / "listings_clean.csv")
    cols = ["price_eur", "price_per_guest", "is_entire_home", "is_short_term", "price_valid",
            "is_duplicate", "duplicate_of", "in_analysis", "exclusion_reason"]
    rows = [{"listing_id": int(r["listing_id"]),
             "props": {c: none_if_na(r[c]) for c in cols}}
            for r in df[["listing_id"] + cols].to_dict("records")]
    for r in rows:
        p = r["props"]
        for c in ("is_entire_home", "is_short_term", "price_valid", "is_duplicate", "in_analysis"):
            p[c] = bool(p[c])
        if p["duplicate_of"] is not None:
            p["duplicate_of"] = int(p["duplicate_of"])
    write(driver, """
        UNWIND $rows AS r
        MATCH (l:Listing {listing_id: r.listing_id})
        SET l += r.props
    """, rows)
    return df


def load_stations(driver) -> pd.DataFrame:
    st = pd.read_csv(PROCESSED / "stations_clean.csv")
    rows = [{"station_id": int(r["station_id"]), "name": r["name"],
             "lines": [int(x) for x in str(r["lines"]).split("|")],
             "lat": float(r["lat"]), "lon": float(r["lon"]),
             "stop_ids": [int(x) for x in str(r["stop_ids"]).split("|")]}
            for r in st.to_dict("records")]
    write(driver, """
        UNWIND $rows AS r
        MERGE (s:Station {station_id: r.station_id})
        SET s.name = r.name, s.lines = r.lines, s.n_lines = size(r.lines),
            s.location = point({latitude: r.lat, longitude: r.lon}), s.source = 'Comune di Milano (cleaned)'
        WITH s, r
        UNWIND r.stop_ids AS sid
        MATCH (m:MetroStop {stop_id: sid})
        MERGE (m)-[:AT_STATION]->(s)
    """, rows)
    return st


def load_landmarks(driver) -> pd.DataFrame:
    df = pd.read_csv(PROCESSED / "landmarks_clean.csv")
    rows = [{"qid": r["qid"], "category": none_if_na(r["category"]), "in_analysis": bool(r["in_analysis"]),
             "exclusion_reason": none_if_na(r["exclusion_reason"]), "coord_spread_m": float(r["coord_spread_m"]),
             "lat": none_if_na(r["lat"]), "lon": none_if_na(r["lon"])}
            for r in df.to_dict("records")]
    write(driver, """
        UNWIND $rows AS r
        MATCH (l:Landmark {qid: r.qid})
        SET l.category = r.category, l.in_analysis = r.in_analysis, l.exclusion_reason = r.exclusion_reason,
            l.coord_spread_m = r.coord_spread_m,
            l.location_clean = CASE WHEN r.in_analysis THEN point({latitude: r.lat, longitude: r.lon}) END
    """, rows)
    return df


def check(driver, expected: dict[str, tuple[str, int]], **params) -> bool:
    print(f"\n{'check':<48}{'expected':>10}{'in Neo4j':>10}")
    ok = True
    for label, (query, exp) in expected.items():
        got = count(driver, query, **params)
        ok &= got == exp
        print(f"{label:<48}{exp:>10}{got:>10}{'' if got == exp else '  <-- MISMATCH'}")
    return ok


def main() -> None:
    if not (PROCESSED / "cleaning_report.json").exists():
        sys.exit("data/processed/ is empty: run `python -m src.clean` first.")
    report = json.loads((PROCESSED / "cleaning_report.json").read_text(encoding="utf-8"))
    driver = get_driver()
    try:
        run_cypher_file(driver, C.SCHEMA / "schema.cypher")
        li = load_listings(driver);  print(f"[listings]  {len(li)} listings updated")
        st = load_stations(driver);  print(f"[metro]     {len(st)} stations")
        lm = load_landmarks(driver); print(f"[landmarks] {len(lm)} landmarks updated")
        ok = check(driver, {
            "Listing with cleaning properties": (
                "MATCH (l:Listing) WHERE l.in_analysis IS NOT NULL RETURN count(l)", len(li)),
            "Listing in_analysis = true": (
                "MATCH (l:Listing {in_analysis: true}) RETURN count(l)", report["listings"]["in_analysis"]),
            "Listing in_analysis with price outside fence": (
                "MATCH (l:Listing {in_analysis: true}) WHERE NOT l.price_eur >= $lo OR NOT l.price_eur <= $hi "
                "OR l.minimum_nights >= 30 OR l.room_type <> 'Entire home/apt' RETURN count(l)", 0),
            "Station": ("MATCH (s:Station) RETURN count(s)", report["metro"]["stations"]),
            "Station with more than one line": (
                "MATCH (s:Station) WHERE s.n_lines > 1 RETURN count(s)", report["metro"]["interchange_stations"]),
            "->AT_STATION (every MetroStop exactly once)": (
                "MATCH (m:MetroStop)-[:AT_STATION]->() WITH m, count(*) AS c WHERE c = 1 RETURN count(m)",
                report["metro"]["stops"]),
            "Landmark in_analysis = true": (
                "MATCH (l:Landmark {in_analysis: true}) WHERE l.location_clean IS NOT NULL RETURN count(l)",
                report["landmarks"]["in_analysis"]),
        }, lo=report["listings"]["price_fence_eur"][0], hi=report["listings"]["price_fence_eur"][1])
    finally:
        driver.close()
    if not ok:
        sys.exit("Some checks failed.")
    print("\nAll checks passed.")


if __name__ == "__main__":
    main()
