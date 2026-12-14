// Neo4j schema - constraints and indexes (executed by `python -m src.load_raw`).
// Every statement is idempotent (IF NOT EXISTS). See schema/README.md for the graph model.

// ---------- uniqueness constraints (one per node label = its key) ----------
CREATE CONSTRAINT listing_id      IF NOT EXISTS FOR (n:Listing)       REQUIRE n.listing_id IS UNIQUE;
CREATE CONSTRAINT host_hash       IF NOT EXISTS FOR (n:Host)          REQUIRE n.host_hash  IS UNIQUE;
CREATE CONSTRAINT neighbourhood   IF NOT EXISTS FOR (n:Neighbourhood) REQUIRE n.name       IS UNIQUE;
CREATE CONSTRAINT nil_id          IF NOT EXISTS FOR (n:NIL)           REQUIRE n.nil_id     IS UNIQUE;
CREATE CONSTRAINT metro_stop_id   IF NOT EXISTS FOR (n:MetroStop)     REQUIRE n.stop_id    IS UNIQUE;
CREATE CONSTRAINT metro_route_id  IF NOT EXISTS FOR (n:MetroRoute)    REQUIRE n.route_id   IS UNIQUE;
CREATE CONSTRAINT landmark_qid    IF NOT EXISTS FOR (n:Landmark)      REQUIRE n.qid        IS UNIQUE;
CREATE CONSTRAINT station_id      IF NOT EXISTS FOR (n:Station)       REQUIRE n.station_id IS UNIQUE;  // STEP 4

// ---------- point indexes for spatial look-ups (WGS84 points) ----------
CREATE POINT INDEX listing_location   IF NOT EXISTS FOR (n:Listing)   ON (n.location);
CREATE POINT INDEX metro_stop_location IF NOT EXISTS FOR (n:MetroStop) ON (n.location);
CREATE POINT INDEX landmark_location  IF NOT EXISTS FOR (n:Landmark)  ON (n.location);

// ---------- property indexes used by the queries ----------
CREATE INDEX listing_room_type IF NOT EXISTS FOR (n:Listing)   ON (n.room_type);
CREATE INDEX listing_in_analysis IF NOT EXISTS FOR (n:Listing) ON (n.in_analysis);           // STEP 4
CREATE POINT INDEX station_location IF NOT EXISTS FOR (n:Station) ON (n.location);           // STEP 4
CREATE POINT INDEX landmark_location_clean IF NOT EXISTS FOR (n:Landmark) ON (n.location_clean); // STEP 4
CREATE INDEX metro_stop_name   IF NOT EXISTS FOR (n:MetroStop) ON (n.name);
CREATE INDEX metro_route_line  IF NOT EXISTS FOR (n:MetroRoute) ON (n.line);
