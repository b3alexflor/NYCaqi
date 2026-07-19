"""Local observation store: parquet files queried through DuckDB.

Two tables under data/store/:
  observations.parquet — one row per (aqsid, parameter, timestamp_gmt)
  sites.parquet        — AirNow site metadata (one row per site × parameter)

AirNow revises recent hours retroactively, so upserts dedupe on the key
keeping the newest pull. Volumes are tiny (~2k rows/day statewide), so
full-file rewrite on upsert is deliberate — no partitioning needed.
"""

from __future__ import annotations

import duckdb
import pandas as pd

from src.config import DATA_DIR

STORE_DIR = DATA_DIR / "store"
OBS_PATH = STORE_DIR / "observations.parquet"
SITES_PATH = STORE_DIR / "sites.parquet"

OBS_KEY = ["aqsid", "parameter", "timestamp_gmt"]


def upsert_observations(new: pd.DataFrame) -> int:
    """Merge new hourly rows into the store; returns rows added/updated."""
    if new.empty:
        return 0
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    cols = ["aqsid", "site_name", "parameter", "units", "value",
            "agency", "gmt_offset", "timestamp_gmt"]
    new = new[[c for c in cols if c in new.columns]].copy()
    if OBS_PATH.exists():
        old = pd.read_parquet(OBS_PATH)
        merged = pd.concat([old, new], ignore_index=True)
    else:
        merged = new
    merged = merged.drop_duplicates(subset=OBS_KEY, keep="last")
    merged = merged.sort_values(["timestamp_gmt", "aqsid", "parameter"])
    merged.to_parquet(OBS_PATH, index=False)
    return len(new)


def upsert_sites(sites: pd.DataFrame) -> None:
    STORE_DIR.mkdir(parents=True, exist_ok=True)
    sites.to_parquet(SITES_PATH, index=False)


def query(sql: str, **params) -> pd.DataFrame:
    """Run SQL against the store; refer to tables as obs and sites."""
    con = duckdb.connect()
    con.execute(f"CREATE VIEW obs AS SELECT * FROM '{OBS_PATH}'")
    if SITES_PATH.exists():
        con.execute(f"CREATE VIEW sites AS SELECT * FROM '{SITES_PATH}'")
    return con.execute(sql, params or None).df()


def series(parameter: str, hours: int) -> pd.DataFrame:
    """Long-form hourly series for one parameter over a trailing window."""
    return query(
        """
        SELECT aqsid, site_name, timestamp_gmt, value
        FROM obs
        WHERE parameter = $parameter
          AND timestamp_gmt >= (SELECT max(timestamp_gmt) FROM obs)
                               - INTERVAL ($hours) HOUR
        ORDER BY timestamp_gmt
        """,
        parameter=parameter,
        hours=hours,
    )


def site_locations() -> pd.DataFrame:
    """One row per site with coordinates."""
    return query(
        """
        SELECT aqsid, any_value(site_name) AS site_name,
               any_value(lat) AS lat, any_value(lon) AS lon,
               list(DISTINCT parameter) AS parameters
        FROM sites GROUP BY aqsid
        """
    )


def stats() -> dict:
    if not OBS_PATH.exists():
        return {"rows": 0, "sites": 0, "first": None, "last": None}
    df = query(
        "SELECT count(*) AS rows, count(DISTINCT aqsid) AS sites,"
        " min(timestamp_gmt) AS first, max(timestamp_gmt) AS last FROM obs"
    )
    row = df.iloc[0]
    return {
        "rows": int(row["rows"]),
        "sites": int(row["sites"]),
        "first": str(row["first"]),
        "last": str(row["last"]),
    }
