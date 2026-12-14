# Neo4j graph schema

Constraints and indexes: [`schema.cypher`](schema.cypher) (run automatically by `python -m src.load_raw`).
This is the **raw (checkpoint) model**: values are stored as delivered by the sources. The cleaning
(STEP 4) and integration (STEP 5) relationships are listed at the end as *planned*.

```
                     (:Dataset)          one node per raw file, with source, URL/query, licence, sha256

 (:Host)-[:HOSTS]->(:Listing)-[:IN_NEIGHBOURHOOD]->(:Neighbourhood)        Inside Airbnb

 (:MetroRoute)-[:HAS_STOP {seq}]->(:MetroStop)        (:NIL)                Comune di Milano

 (:Landmark)                                                                Wikidata
```

## Nodes

| Label | Key (unique) | Source file | Main properties |
|---|---|---|---|
| `Listing` | `listing_id` | `airbnb_listings.csv.gz` | `location` (point), `latitude`, `longitude`, `room_type`, `property_type`, `accommodates`, `price` (raw text, e.g. `"$203.37"`), `minimum_nights`, `availability_*`, `number_of_reviews`, `review_scores_*`, `neighbourhood_cleansed`, … (up to 56 source columns, names unchanged) |
| `Host` | `host_hash` | `airbnb_listings.csv.gz` | `host_since`, `host_is_superhost`, `host_listings_count`, `calculated_host_listings_count*`, … |
| `Neighbourhood` | `name` | `airbnb_neighbourhoods.geojson` | `neighbourhood_group`, `geometry_geojson` (MultiPolygon, WGS84, as text) |
| `NIL` | `nil_id` | `comune_nil_boundaries.geojson` | `name`, `valid_from`, `valid_to`, `plan`, `shape_area`, `shape_length`, `geometry_geojson` |
| `MetroStop` | `stop_id` (= `id_amat`) | `comune_metro_stops.json` | `name`, `lines` (raw text, e.g. `"3,5"`), `location` (point) |
| `MetroRoute` | `route_id` (= `percorso`) | `comune_metro_routes.json` | `line`, `mode`, `name`, `length_km`, `n_stops`, `centroid` (point) |
| `Landmark` | `qid` (Wikidata id) | `wikidata_landmarks.json` | `name`, `name_lang`, `sitelinks`, `types` (list), `location` (point), `locations` (all points), `n_coordinates` |
| `Dataset` | `file` | `manifest.json` | `source`, `method`, `url`, `licence`, `records`, `retrieved_utc`, `sha256` |

Every source node also has `source` (the provider's name). All points are WGS84 (`srid 4326`).

## Relationships

| Relationship | Meaning | Built from |
|---|---|---|
| `(Host)-[:HOSTS]->(Listing)` | the host offers the listing | `host_id` column (hashed) |
| `(Listing)-[:IN_NEIGHBOURHOOD]->(Neighbourhood)` | area assigned by Inside Airbnb | `neighbourhood_cleansed` column |
| `(MetroRoute)-[:HAS_STOP {seq}]->(MetroStop)` | the route serves the stop at position `seq` | `comune_metro_route_stops.json` (`percorso`, `num`, `id_ferm`) |

## Decisions taken while loading

- **Privacy.** Columns that identify people are not stored: listing URL, picture, title, description,
  neighbourhood overview, and host name, URL, profile id, location, "about" text, pictures and neighbourhood
  (`config.AIRBNB_PERSONAL_COLUMNS`). `host_id` is replaced by `host_hash` = first 16 hex chars of
  HMAC-SHA256(`HOST_ID_SALT`, host_id); the salt is kept in `.env`. The loader checks that none of these
  properties exist in Neo4j.
- **Host attributes on `Host`.** Columns describing the host (not the listing) are stored once on `Host`.
- **Missing values.** Empty strings become missing properties (Neo4j does not store nulls).
- **Wikidata.** The SPARQL result has one row per (item, coordinate): 311 rows, 299 items. Rows are grouped
  by item; `location` is the first coordinate, `locations` all of them (12 items have more than one).
- **Geometries.** Polygons are kept as GeoJSON text; spatial joins are computed in Python (GeoPandas,
  EPSG:32632) and stored back as relationships.

## Added by cleaning (STEP 4, `python -m src.load_clean`)

Raw properties are kept unchanged; the cleaned values are added next to them.

```
 (:MetroStop)-[:AT_STATION]->(:Station)        interchanges published as one stop per line become one station
```

| Label | New properties |
|---|---|
| `Listing` | `price_eur`, `price_per_guest`, `is_entire_home`, `is_short_term`, `price_valid`, `is_duplicate`, `duplicate_of`, `in_analysis`, `exclusion_reason` (first rule that excludes the listing) |
| `Station` (new, key `station_id` = lowest member `stop_id`) | `name`, `lines` (list of int), `n_lines`, `location` (mean of the member stops) |
| `Landmark` | `category`, `in_analysis`, `exclusion_reason`, `location_clean` (centroid, only for landmarks in the analysis), `coord_spread_m` |

| Relationship | Meaning |
|---|---|
| `(MetroStop)-[:AT_STATION]->(Station)` | every stop belongs to exactly one station (130 -> 125) |

## Planned (STEP 5)

| Relationship | Meaning |
|---|---|
| `(Station)-[:NEXT {line}]->(Station)` | consecutive stations on a line (network for stops-from-Duomo) |
| `(Listing)-[:NEAREST_STATION {distance_m}]->(Station)` | nearest metro station |
| `(Listing)-[:NEAR_LANDMARK {distance_m}]->(Landmark)` | landmarks within 750 m |
| `(Listing)-[:IN_NIL]->(NIL)` | point-in-polygon of the listing in the official NIL area |
