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
| 3 | `python -m src.clean` | cleans the raw files into `data/processed/` and writes `cleaning_report.json` |
| 4 | `python -m src.load_clean` | adds the cleaned values to Neo4j (`:Station` nodes, cleaned properties), then runs the checks |
| 5 | `python -m src.run_queries` | runs every query in `queries/` and saves the results in `results/` |

`notebooks/01_eda_cleaning.ipynb` (saved with its outputs) explains every cleaning rule. To run it again:
`python -m jupyter nbconvert --to notebook --execute --inplace notebooks/01_eda_cleaning.ipynb`.
Re-running step 2 replaces the listing properties, so run steps 3-4 again after it.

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

## STEP 4: Exploration and cleaning
`python -m src.clean` reads only `data/raw/` and applies the rules below; the reasons, with tables and charts,
are in [`notebooks/01_eda_cleaning.ipynb`](notebooks/01_eda_cleaning.ipynb). `python -m src.load_clean` adds the
results to Neo4j **without overwriting the raw properties**, so quality can be compared before and after (STEP 5).

| Rule | Data | What it does | Records |
|---|---|---|---|
| L1 | listings | `price` text `"$1,234.00"` -> `price_eur` (EUR; Inside Airbnb writes `$` for the local currency) | 3,684 without a price |
| L2 | listings | plausible range = Tukey fence k=3 on log(price) of entire homes with short stays: EUR 22.89-1,416.44 | 141 outside (19 below, 122 above) |
| L3 | listings | short-term = `minimum_nights < 30` (30+ nights is a lease in Italy) | 3,662 not short-term (incl. 152 missing) |
| L4 | listings | entire homes only (`room_type = 'Entire home/apt'`) | 3,029 rooms |
| L5 | listings | same host, exact same coordinates, room type, size and price = one unit listed several times; keep lowest id | 191 duplicates |
| M1 | metro | stops < 300 m apart, same name key, no line in common = one `:Station` (DUOMO, CADORNA, LORETO, LOTTO, SANT'AMBROGIO) | 130 stops -> 125 stations |
| W1 | Wikidata | several coordinates: centroid if within 100 m, else dropped | 12 items, 3 dropped |
| W2 | Wikidata | outside the bounding box of the NIL areas: dropped | 2 |
| W3 | Wikidata | stations (duplicate the metro data) and non-places (events, companies, districts, streets, artworks) dropped; others get a `category` | 113 stations, 36 non-places |

Result: **17,090 listings** in the analysis set (`in_analysis = true`, with `exclusion_reason` for the others),
**125 stations**, **145 landmarks**. Counts per rule: [`data/processed/cleaning_report.json`](data/processed/cleaning_report.json).
`src.load_clean` checks that Neo4j holds the same counts and that no listing in the analysis set breaks a rule.

## Queries
| File | Question |
|---|---|
| [`q0_checkpoint_listings_by_neighbourhood.cypher`](queries/q0_checkpoint_listings_by_neighbourhood.cypher) | Checkpoint, raw data: number of listings, median asking price and share of entire homes in the 15 largest neighbourhoods |

Results: `results/*.csv`.

## Repository layout
```
src/        acquire.py, load_raw.py, clean.py, load_clean.py, run_queries.py, config.py, db.py
notebooks/  01_eda_cleaning.ipynb (EDA and cleaning, with outputs)
schema/     schema.cypher (constraints, indexes), README.md (graph model)
queries/    Cypher queries
results/    query results (CSV)
data/raw/   raw files (not committed, attached to the releases) + manifest.json
data/processed/  cleaned tables (not committed, regenerated by src.clean) + cleaning_report.json
```
