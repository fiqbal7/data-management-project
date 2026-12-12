# Short-term rentals vs metro and landmarks in Milan

**RQ1** Do listings near metro stations or landmarks charge more?
**RQ2** How does price change with network distance from the centre (metro stops from Duomo)?
DBMS: Neo4j.

## Data sources

| # | Source | Method | Files in `data/raw/` | Licence |
|---|---|---|---|---|
| 1 | Inside Airbnb, Milan snapshot 2026-09-19 | direct download | `airbnb_listings.csv.gz`, `airbnb_neighbourhoods.geojson` | CC BY 4.0 |
| 2 | Comune di Milano open data | CKAN REST API (`package_show`, paged `datastore_search`) | `comune_metro_stops.json`, `comune_metro_routes.json`, `comune_metro_route_stops.json`, `comune_nil_boundaries.geojson` | CC BY |
| 3 | Wikidata | SPARQL query | `wikidata_landmarks.json` | CC0 |

## Setup
Requirements: Python 3.11+ and Neo4j 5.x (tested with Neo4j 2026.11 via Neo4j Desktop).
```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env                                # Windows: copy .env.example .env
```
Fill in `.env` with your Neo4j connection and password, and any private random string as `HOST_ID_SALT`.
`.env` is git-ignored. No API key is needed.

## Run order
All commands run from the repository root. Start the Neo4j database first.

| # | Command | What it does |
|---|---|---|
| 1 | `python -m src.acquire` | downloads the raw data into `data/raw/` (skip it and use the release files instead, see below) |
| 2 | `python -m src.load_raw` | creates the schema and loads the raw data into Neo4j, then runs the checks |
| 3 | `python -m src.run_queries` | runs every query in `queries/` and saves the results in `results/` |

## Data access without the APIs
The raw files are attached to the GitHub release `checkpoint`. Download them into `data/raw/` and check them
against `data/raw/manifest.json`, which lists the SHA-256 hash of each file. Then start from step 2.

## STEP 2: Acquisition
Run from the repository root:
```bash
python -m src.acquire            # downloads only missing files
python -m src.acquire --force    # downloads everything again
```
The script saves every file unchanged in `data/raw/` and writes `data/raw/manifest.json` with the source,
URL or query, licence, retrieval time, record count, size and SHA-256 hash of each file.
The raw files are not committed (see `.gitignore`); they are attached to the `checkpoint` and `final` releases.
Only the manifest is committed.

## STEP 2: Storage in Neo4j
`python -m src.load_raw` reads only the files in `data/raw/` and loads them with the model described in
[`schema/README.md`](schema/README.md); constraints and indexes are in [`schema/schema.cypher`](schema/schema.cypher).
Values are stored as the sources deliver them; cleaning is STEP 4. Columns that identify people (host names,
profile URLs, photos, free text) are never stored, and `host_id` is replaced by a salted hash.
The load is idempotent (`MERGE` on node keys); `--reset` first deletes this project's nodes.

At the end the script checks that the number of nodes and relationships in Neo4j equals the number of
records in the raw files, and that no personal-data property exists. Expected result:

| Nodes | Count | Relationships | Count |
|---|---|---|---|
| `Listing` | 25,338 | `HOSTS` | 25,338 |
| `Host` | 11,475 | `IN_NEIGHBOURHOOD` | 25,338 |
| `Neighbourhood` | 88 | `HAS_STOP` | 650 |
| `NIL` | 88 | | |
| `MetroStop` | 130 | | |
| `MetroRoute` | 31 | | |
| `Landmark` | 299 (from 311 Wikidata rows) | | |
| `Dataset` | 7 | | |

## Queries
| File | Question |
|---|---|
| [`q0_checkpoint_listings_by_neighbourhood.cypher`](queries/q0_checkpoint_listings_by_neighbourhood.cypher) | Checkpoint, raw data: number of listings, median asking price and share of entire homes in the 15 largest neighbourhoods |

Results: `results/*.csv`.

## Repository layout
```
src/        acquire.py, load_raw.py, run_queries.py, config.py, db.py
schema/     schema.cypher (constraints, indexes), README.md (graph model)
queries/    Cypher queries
results/    query results (CSV)
data/raw/   raw files (not committed, attached to the releases) + manifest.json
```
