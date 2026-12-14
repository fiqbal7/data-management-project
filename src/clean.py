"""STEP 4 - Clean the raw data.

Reads ONLY the saved files in data/raw/ (no API calls), applies the cleaning rules below and writes
the cleaned tables to data/processed/, plus data/processed/cleaning_report.json with the number of
records affected by each rule. `python -m src.load_clean` then stores the results in Neo4j.

Rules (the reasons are in notebooks/01_eda_cleaning.ipynb):
  Airbnb listings
    L1 price       text "$1,234.00" -> number (EUR: Inside Airbnb uses "$" for the local currency)
    L2 price range plausible range = Tukey fence k=3 on log(price), computed on entire homes for
                   short stays; prices outside it (and missing prices) are not used
    L3 short-term  minimum_nights < 30 (Italian law: >= 30 nights is a lease, not a tourist stay)
    L4 entire home room_type == "Entire home/apt"
    L5 duplicates  same host, exact same coordinates, room type, size and price = one unit listed
                   several times; the lowest listing_id of each group is kept
    -> in_analysis = L2 and L3 and L4 and not L5;  price_per_guest = price_eur / accommodates
  Metro stops
    M1 interchanges  stops less than 300 m apart, with the same name (after removing "M1"-style
                     suffixes and "S."/"SAN" prefixes) and no line in common are one :Station
  Wikidata landmarks
    W1 coordinates   items with several coordinates: centroid if they are within 100 m, else dropped
    W2 extent        items outside the bounding box of the Comune di Milano NIL areas are dropped
    W3 type          stations (would duplicate the metro data) and non-places (events, companies,
                     districts, streets, artworks, ...) are dropped; the rest get a category

Usage (from the repository root):
    python -m src.clean
"""
from __future__ import annotations

import csv
import gzip
import json
import re
from collections import defaultdict

import numpy as np
import pandas as pd

from src import config as C

PROCESSED = C.ROOT / "data" / "processed"

INTERCHANGE_MAX_M = 300
LANDMARK_COORD_SPREAD_MAX_M = 100
PRICE_FENCE_K = 3.0


def haversine_m(lat1, lon1, lat2, lon2):
    lat1, lon1, lat2, lon2 = map(np.radians, (lat1, lon1, lat2, lon2))
    a = np.sin((lat2 - lat1) / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * np.arcsin(np.sqrt(a))


# ===================================================================== listings
LISTING_COLUMNS = ["id", "host_id", "latitude", "longitude", "neighbourhood_cleansed", "room_type",
                   "property_type", "accommodates", "bedrooms", "beds", "price", "minimum_nights",
                   "availability_365", "number_of_reviews", "review_scores_rating"]


def read_listings() -> pd.DataFrame:
    """Raw listings, only the columns needed (no personal data; host_id is used in memory only)."""
    with gzip.open(C.RAW / "airbnb_listings.csv.gz", "rt", encoding="utf-8", newline="") as f:
        return pd.read_csv(f, usecols=LISTING_COLUMNS, dtype={"id": "int64", "host_id": "string"})


def parse_price(s: pd.Series) -> pd.Series:
    return pd.to_numeric(s.str.replace(r"[$,\s]", "", regex=True), errors="coerce")


def price_fence(prices: pd.Series, k: float = PRICE_FENCE_K) -> tuple[float, float]:
    """Tukey fence on log(price): [Q1 - k*IQR, Q3 + k*IQR], back-transformed to EUR."""
    logp = np.log(prices.dropna())
    q1, q3 = logp.quantile([0.25, 0.75])
    iqr = q3 - q1
    return float(np.exp(q1 - k * iqr)), float(np.exp(q3 + k * iqr))


def clean_listings(raw: pd.DataFrame) -> tuple[pd.DataFrame, dict]:
    df = raw.rename(columns={"id": "listing_id", "neighbourhood_cleansed": "neighbourhood"}).copy()
    df["price_eur"] = parse_price(df["price"])
    df["is_entire_home"] = df["room_type"].eq("Entire home/apt")
    df["is_short_term"] = df["minimum_nights"].lt(30)          # missing minimum_nights -> False

    lo, hi = price_fence(df.loc[df.is_entire_home & df.is_short_term, "price_eur"])
    df["price_valid"] = df["price_eur"].between(lo, hi)        # missing price -> False

    key = ["host_id", "latitude", "longitude", "room_type", "accommodates", "bedrooms", "beds", "price"]
    df = df.sort_values("listing_id")
    df["is_duplicate"] = df.duplicated(key, keep="first") & df["host_id"].notna()
    df["duplicate_of"] = np.where(df["is_duplicate"],
                                  df.groupby(key, dropna=False)["listing_id"].transform("min"), pd.NA)

    df["in_analysis"] = df.price_valid & df.is_short_term & df.is_entire_home & ~df.is_duplicate
    df["price_per_guest"] = (df["price_eur"] / df["accommodates"]).round(2)

    # first rule that excludes the listing (for the funnel and for querying in Neo4j)
    reasons = [("price_missing", df.price_eur.isna()), ("price_out_of_range", ~df.price_valid),
               ("not_entire_home", ~df.is_entire_home), ("not_short_term", ~df.is_short_term),
               ("duplicate", df.is_duplicate)]
    df["exclusion_reason"] = pd.NA
    for name, mask in reversed(reasons):
        df.loc[mask, "exclusion_reason"] = name

    report = {
        "rows": len(df),
        "price_missing": int(df.price_eur.isna().sum()),
        "price_fence_eur": [round(lo, 2), round(hi, 2)],
        "price_below_fence": int((df.price_eur < lo).sum()),
        "price_above_fence": int((df.price_eur > hi).sum()),
        "not_entire_home": int((~df.is_entire_home).sum()),
        "minimum_nights_missing": int(df.minimum_nights.isna().sum()),
        "not_short_term": int((~df.is_short_term).sum()),
        "duplicates": int(df.is_duplicate.sum()),
        "exclusion_reason_first": df.exclusion_reason.value_counts().to_dict(),
        "in_analysis": int(df.in_analysis.sum()),
    }
    out = df.drop(columns=["host_id", "price"]).sort_values("listing_id")
    return out, report


# ======================================================================= metro
LINE_SUFFIX = re.compile(r"\s+M\d$")
SAINT_PREFIX = re.compile(r"^(S\.\s*|SAN\s+|SANT'\s*|SANTA\s+|SANTO\s+)")


def station_key(name: str) -> str:
    """'DUOMO M1' -> 'DUOMO', 'S.AMBROGIO' / 'SAN AMBROGIO' -> 'AMBROGIO', 'LOTTO FIERAMILANOCITY' -> 'LOTTO'."""
    n = SAINT_PREFIX.sub("", LINE_SUFFIX.sub("", name.upper().strip()))
    return n.split()[0]


def clean_stations(stops: list[dict]) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
    s = pd.DataFrame(stops)[["id_amat", "nome", "linee", "LAT_Y_4326", "LONG_X_4326"]]
    s.columns = ["stop_id", "name", "lines_raw", "lat", "lon"]
    s["lines"] = s.lines_raw.astype(str).str.split(",").apply(lambda l: sorted(int(x) for x in l if x.strip()))
    s["key"] = s.name.map(station_key)

    # union-find over pairs that satisfy rule M1
    parent = {i: i for i in s.stop_id}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    merged_pairs = []
    rows = s.to_dict("records")
    for i, a in enumerate(rows):
        for b in rows[i + 1:]:
            d = haversine_m(a["lat"], a["lon"], b["lat"], b["lon"])
            if d < INTERCHANGE_MAX_M and a["key"] == b["key"] and not set(a["lines"]) & set(b["lines"]):
                parent[find(b["stop_id"])] = find(a["stop_id"])
                merged_pairs.append({"stop_a": a["name"], "stop_b": b["name"], "distance_m": round(float(d))})
    s["station_id"] = s.stop_id.map(find)

    def display_name(names):
        stripped = sorted({LINE_SUFFIX.sub("", n) for n in names}, key=lambda n: (-len(n), n))
        return stripped[0]

    st = (s.groupby("station_id")
            .agg(name=("name", display_name), lines=("lines", lambda ls: sorted({x for l in ls for x in l})),
                 lat=("lat", "mean"), lon=("lon", "mean"), stop_ids=("stop_id", lambda x: sorted(x)))
            .reset_index())
    st["n_lines"] = st.lines.str.len()
    report = {"stops": len(s), "stations": len(st), "merged_pairs": merged_pairs,
              "interchange_stations": int((st.n_lines > 1).sum())}
    return st, s[["stop_id", "name", "station_id"]], report


# =================================================================== landmarks
POINT_RE = re.compile(r"Point\(\s*([-\d.eE]+)\s+([-\d.eE]+)\s*\)")

TRANSPORT_TYPES = {
    "metro station", "underground station", "underground railway station", "railway station",
    "railway station above ground", "railway stop", "station located on surface", "elevated station",
    "dead-end railway station", "rapid transit", "railway line",
}
# category -> Wikidata types (P31 labels). The first category that matches wins.
CATEGORIES = {
    "religious": {
        "church building", "basilica", "minor basilica", "cathedral", "Catholic cathedral", "chapel",
        "parish church", "Catholic parish church", "abbey", "abbey church", "convent", "monastery",
        "Carthusian monastery", "oratory", "shrine", "synagogue", "early Christian basilica",
        "former church building", "destroyed church", "Statue of Our Lady"},
    "museum_culture": {
        "museum", "art museum", "private museum", "museum of modern art", "museum of a public entity",
        "historic house museum", "religious museum", "technology museum", "specialized museum",
        "history museum", "science museum", "natural history museum", "archaeological museum",
        "egyptological museum", "ethnographic museum", "industry museum", "military museum",
        "music museum", "musical instrument museum", "theatre museum", "palazzo museum",
        "museum building", "pinacotheca", "art gallery", "public aquarium", "opera house",
        "theatre building", "former theater", "auditorium", "music venue", "movie theater",
        "national library", "public library", "state public library", "private library",
        "conservation library", "archives", "astronomical observatory"},
    "architecture": {
        "Palazzo", "city palace", "royal palace", "royal villa", "villa", "castle", "city gate",
        "triumphal arch", "tower", "skyscraper", "monument", "outdoor sculpture", "architectural ensemble",
        "building complex", "colonnade", "loggia", "broletto", "commercial gallery", "cemetery",
        "monumental cemetery", "archaeological site", "office building", "multifamily residential",
        "domus", "city hall", "tollbooth", "finial", "pavilion", "unfinished building",
        "building or structure under construction", "destroyed building or structure", "cultural heritage"},
    "park_square": {"urban park", "botanical garden", "square", "pedestrian zone", "Cathedral Square"},
    "sport_venue": {"Olympic stadium", "multi-purpose stadium", "association football venue", "sports venue",
                    "indoor arena", "indoor ice rink", "rugby union venue", "Olympic Village"},
    "education_health": {
        "university", "public research university", "private university", "Catholic university",
        "university of technology", "academic institution", "academy of fine arts", "art academy",
        "conservatory", "design school", "fashion school", "drama school", "school", "private school",
        "educational institution", "research institute", "hospital", "public hospital",
        "university hospital", "Istituti di Ricovero e Cura a Carattere Scientifico", "retirement home"},
}


def milan_bbox() -> tuple[float, float, float, float]:
    """(min_lon, min_lat, max_lon, max_lat) of the official NIL areas (Comune di Milano)."""
    xs, ys = [], []

    def walk(c):
        if isinstance(c[0], (int, float)):
            xs.append(c[0]); ys.append(c[1])
        else:
            for x in c:
                walk(x)

    gj = json.loads((C.RAW / "comune_nil_boundaries.geojson").read_text(encoding="utf-8"))
    for f in gj["features"]:
        walk(f["geometry"]["coordinates"])
    return min(xs), min(ys), max(xs), max(ys)


def categorise(types: list[str]) -> tuple[str | None, str | None]:
    """(category, exclusion reason)."""
    ts = set(types)
    if ts & TRANSPORT_TYPES:
        return None, "transport_station"
    for cat, members in CATEGORIES.items():
        if ts & members:
            return cat, None
    return None, "not_a_place"


def clean_landmarks(bindings: list[dict]) -> tuple[pd.DataFrame, dict]:
    items: dict[str, dict] = {}
    coords = defaultdict(list)
    for b in bindings:
        qid = b["item"]["value"].rsplit("/", 1)[-1]
        m = POINT_RE.fullmatch(b["coord"]["value"].strip())
        if m:
            coords[qid].append((float(m[2]), float(m[1])))          # WKT is (lon lat)
        items.setdefault(qid, {"qid": qid, "name": b["itemLabel"]["value"], "sitelinks": int(b["sitelinks"]["value"]),
                               "types": [t for t in b.get("types", {}).get("value", "").split("|") if t]})
    min_lon, min_lat, max_lon, max_lat = milan_bbox()

    rows = []
    for qid, it in items.items():
        pts = np.array(coords[qid])
        lat, lon = pts.mean(axis=0) if len(pts) else (np.nan, np.nan)
        spread = max((haversine_m(*p, *q) for p in pts for q in pts), default=0.0)
        category, reason = categorise(it["types"])
        if len(pts) == 0:
            reason = "no_coordinates"
        elif spread > LANDMARK_COORD_SPREAD_MAX_M:
            reason = "conflicting_coordinates"
        elif not (min_lat <= lat <= max_lat and min_lon <= lon <= max_lon):
            reason = "outside_milan"
        rows.append({**it, "types": "|".join(it["types"]), "lat": round(float(lat), 7), "lon": round(float(lon), 7),
                     "n_coordinates": len(pts), "coord_spread_m": round(float(spread), 1),
                     "category": category, "exclusion_reason": reason, "in_analysis": reason is None})
    df = pd.DataFrame(rows).sort_values("qid")
    report = {"rows": len(bindings), "items": len(df),
              "multi_coordinate_items": int((df.n_coordinates > 1).sum()),
              "exclusion_reason": df.exclusion_reason.value_counts().to_dict(),
              "in_analysis": int(df.in_analysis.sum()),
              "category": df.loc[df.in_analysis, "category"].value_counts().to_dict()}
    return df, report


# ======================================================================== main
def main() -> None:
    PROCESSED.mkdir(parents=True, exist_ok=True)
    listings, rep_l = clean_listings(read_listings())
    stops = json.loads((C.RAW / "comune_metro_stops.json").read_text(encoding="utf-8"))
    stations, stop_map, rep_m = clean_stations(stops)
    wd = json.loads((C.RAW / "wikidata_landmarks.json").read_text(encoding="utf-8"))["results"]["bindings"]
    landmarks, rep_w = clean_landmarks(wd)

    listings.to_csv(PROCESSED / "listings_clean.csv", index=False)
    st = stations.assign(lines=stations.lines.map(lambda l: "|".join(map(str, l))),
                         stop_ids=stations.stop_ids.map(lambda l: "|".join(map(str, l))))
    st.to_csv(PROCESSED / "stations_clean.csv", index=False)
    stop_map.to_csv(PROCESSED / "stop_to_station.csv", index=False)
    landmarks.to_csv(PROCESSED / "landmarks_clean.csv", index=False, quoting=csv.QUOTE_NONNUMERIC)
    report = {"listings": rep_l, "metro": rep_m, "landmarks": rep_w}
    (PROCESSED / "cleaning_report.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"[listings]  {rep_l['rows']} rows -> {rep_l['in_analysis']} in analysis  "
          f"(price fence {rep_l['price_fence_eur'][0]}-{rep_l['price_fence_eur'][1]} EUR)")
    for k, v in rep_l["exclusion_reason_first"].items():
        print(f"              excluded, {k:<20}{v:>6}")
    print(f"[metro]     {rep_m['stops']} stops -> {rep_m['stations']} stations "
          f"({rep_m['interchange_stations']} interchanges)")
    for p in rep_m["merged_pairs"]:
        print(f"              merged {p['stop_a']} + {p['stop_b']} ({p['distance_m']} m)")
    print(f"[landmarks] {rep_w['items']} items -> {rep_w['in_analysis']} in analysis")
    for k, v in rep_w["exclusion_reason"].items():
        print(f"              excluded, {k:<24}{v:>4}")
    print(f"\nOutput: {PROCESSED.relative_to(C.ROOT)}/")


if __name__ == "__main__":
    main()
