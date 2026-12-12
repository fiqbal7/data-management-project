"""Neo4j connection helper. Credentials come from .env (see .env.example)."""
from __future__ import annotations

from neo4j import Driver, GraphDatabase

from src import config as C


def get_driver() -> Driver:
    if not C.NEO4J_PASSWORD:
        raise SystemExit("NEO4J_PASSWORD is not set: copy .env.example to .env and fill it in.")
    driver = GraphDatabase.driver(C.NEO4J_URI, auth=(C.NEO4J_USER, C.NEO4J_PASSWORD))
    try:
        driver.verify_connectivity()
    except Exception as e:
        driver.close()
        raise SystemExit(f"Cannot connect to Neo4j at {C.NEO4J_URI}: is the database running?\n  {e}") from None
    return driver


def run_cypher_file(driver: Driver, path) -> None:
    """Run every ';'-separated statement of a .cypher file (comment lines are skipped)."""
    text = "\n".join(l for l in path.read_text(encoding="utf-8").splitlines() if not l.strip().startswith("//"))
    for stmt in (s.strip() for s in text.split(";")):
        if stmt:
            driver.execute_query(stmt, database_=C.NEO4J_DATABASE)
