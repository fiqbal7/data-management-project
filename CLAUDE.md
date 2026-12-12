# Project context for Claude Code

University of Milano-Bicocca, Data Management course project (exam session January 2027).
Student: Fahad Iqbal. Private GitHub repo with both professors (cremarco, andreamaurino) invited.

## Research questions
- RQ1: Do Airbnb listings near metro stations or landmarks charge more?
- RQ2: How does price change with network distance from the centre (metro stops from Duomo)?

## Data sources (3)
1. Inside Airbnb, Milan snapshot 2026-09-19 - direct download (listings.csv.gz, neighbourhoods.geojson)
2. Comune di Milano open data - CKAN API https://dati.comune.milano.it/api/3/action/
   - ds535 metro stops, ds539 metro routes, ds533 route composition (stop order), ds964 NIL boundaries (GeoJSON)
3. Wikidata - SPARQL query for notable places in Milan (Q490), >= 8 sitelinks
DBMS: Neo4j (one DBMS only). Spatial work in Python (GeoPandas, UTM 32N / EPSG:32632), results stored as relationships.

## Course rules that code must respect
- Steps: 1 plan, 2 acquire+store, 3 checkpoint release (tag `checkpoint`), 4 explore+clean,
  5 integrate+quality (>= 2 quality dimensions, measured before/after; integration errors measured),
  6 document+submit (tag `final`), 7 oral discussion.
- Checkpoint = acquisition code runs, data in Neo4j, schema in repo, >= 1 query, raw data attached to the release.
- Final release: >= 3 queries on integrated data.
- Reproducible from saved data without API calls: README (setup, data access, run order), dependency file,
  notebooks with outputs kept, simple checks (required columns, expected query results), small data sample.
- Secrets in .env (git-ignored). No personal data in Git or sent to AI tools (drop Airbnb host names/URLs; hash host_id).
- Commit after each session with descriptive messages; never force-push; never delete or re-tag releases.
- Every generative-AI use must be declared in the report appendix (phase, date, member, tool/model, purpose,
  prompt and iterations, verification, link to conversation).

## Plan
- Week 1 (12-18 Dec): acquisition (DONE: src/acquire.py), load raw data into Neo4j + schema + 1 query, publish `checkpoint`
- Week 2: EDA + cleaning (price parsing and plausible range, short-term = min nights < 30, entire homes,
  price per guest, duplicates, merge interchange stations e.g. DUOMO M1/M3, clean Wikidata)
- Week 3: integration (metro NEXT network, nearest station + distance, stops from Duomo, landmarks within 750 m,
  listing -> NIL), measure integration errors
- Week 4: quality before/after, queries Q1 metro-distance bands, Q2 landmark counts, Q3 within-NIL check, Q4 stops from Duomo
- Week 5: README, checks, report PDF (English), slides, AI appendix, `final` release, submission form

## Conventions
- Run scripts from repo root as modules: `python -m src.acquire`
- Raw files in data/raw/ (not committed; manifest.json is). Processed files in data/processed/.
