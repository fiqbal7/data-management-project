"""Project configuration: paths and data-source definitions.

Research questions
  RQ1  Do listings near metro stations or landmarks charge more?
  RQ2  How does price change with network distance from the centre (metro stops from Duomo)?
"""
import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
RAW = ROOT / "data" / "raw"
RAW.mkdir(parents=True, exist_ok=True)
SCHEMA = ROOT / "schema"
QUERIES = ROOT / "queries"
RESULTS = ROOT / "results"

# ---------------------------------------------------------------------------
# Neo4j connection - secrets are read from .env (git-ignored, see .env.example)
# ---------------------------------------------------------------------------
load_dotenv(ROOT / ".env")
NEO4J_URI = os.getenv("NEO4J_URI", "neo4j://127.0.0.1:7687")
NEO4J_USER = os.getenv("NEO4J_USER", "neo4j")
NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD")
NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")
HOST_ID_SALT = os.getenv("HOST_ID_SALT")

# ---------------------------------------------------------------------------
# Privacy: Airbnb columns that identify people (names, profile URLs, photos, free text
# written by or about the host). They are dropped before anything is stored in Neo4j;
# host_id is replaced by a salted hash (HMAC-SHA256 with HOST_ID_SALT).
# ---------------------------------------------------------------------------
AIRBNB_PERSONAL_COLUMNS = [
    "listing_url", "picture_url", "name", "description", "neighborhood_overview",
    "host_url", "host_profile_id", "host_profile_url", "host_name", "host_location",
    "host_about", "host_thumbnail_url", "host_picture_url", "host_neighbourhood",
]
# Columns that describe the host rather than the listing: stored on the :Host node
AIRBNB_HOST_COLUMNS = [
    "host_since", "hosts_time_as_user_years", "hosts_time_as_user_months",
    "hosts_time_as_host_years", "hosts_time_as_host_months", "host_response_time",
    "host_response_rate", "host_acceptance_rate", "host_is_superhost", "host_listings_count",
    "host_total_listings_count", "host_verifications", "host_has_profile_pic",
    "host_identity_verified", "calculated_host_listings_count",
    "calculated_host_listings_count_entire_homes", "calculated_host_listings_count_private_rooms",
    "calculated_host_listings_count_shared_rooms",
]

# Identify the project to the APIs (polite use of public endpoints)
HTTP_HEADERS = {"User-Agent": "BicoccaDataManagementProject/1.0 (university coursework)"}

# ---------------------------------------------------------------------------
# Source 1 - Inside Airbnb, Milan (direct download of a scraped snapshot)
# The snapshot date is fixed so that the data can be reproduced.
# ---------------------------------------------------------------------------
AIRBNB_SNAPSHOT = "2026-09-19"
AIRBNB_BASE = f"https://data.insideairbnb.com/italy/lombardy/milan/{AIRBNB_SNAPSHOT}"
AIRBNB_FILES = {
    # file name in data/raw         : URL
    "airbnb_listings.csv.gz": f"{AIRBNB_BASE}/data/listings.csv.gz",
    "airbnb_neighbourhoods.geojson": f"{AIRBNB_BASE}/visualisations/neighbourhoods.geojson",
}

# ---------------------------------------------------------------------------
# Source 2 - Comune di Milano open data portal (CKAN REST API)
# Resource ids are NOT hard-coded: they are read from package_show at run time.
# ---------------------------------------------------------------------------
CKAN_API = "https://dati.comune.milano.it/api/3/action"
COMUNE_DATASETS = {
    # file name stem      : (dataset id, how to fetch)
    "metro_stops":        ("ds535_atm-fermate-linee-metropolitane", "datastore"),
    "metro_routes":       ("ds539_atm-percorsi-linee-metropolitane", "datastore"),
    "metro_route_stops":  ("ds533_atm-composizione-percorsi-linee-metropolitane", "datastore"),
    "nil_boundaries":     ("ds964-nil-vigenti-pgt-2030", "geojson"),
}

# ---------------------------------------------------------------------------
# Source 3 - Wikidata (SPARQL query)
# Notable places located (directly or transitively) in Milan (Q490) with coordinates.
# "Notable" = an article in at least MIN_SITELINKS Wikimedia projects.
# ---------------------------------------------------------------------------
WIKIDATA_ENDPOINT = "https://query.wikidata.org/sparql"
MIN_SITELINKS = 8
WIKIDATA_QUERY = f"""
SELECT ?item ?itemLabel ?coord ?sitelinks
       (GROUP_CONCAT(DISTINCT ?typeLabel; separator="|") AS ?types)
WHERE {{
  ?item wdt:P131+ wd:Q490 ;
        wdt:P625 ?coord ;
        wikibase:sitelinks ?sitelinks .
  FILTER(?sitelinks >= {MIN_SITELINKS})
  OPTIONAL {{ ?item wdt:P31 ?t . ?t rdfs:label ?typeLabel FILTER(lang(?typeLabel) = "en") }}
  SERVICE wikibase:label {{ bd:serviceParam wikibase:language "it,en". }}
}}
GROUP BY ?item ?itemLabel ?coord ?sitelinks
"""
