"""Backfill the local store from the AirNow archive.

Usage: venv/bin/python scripts/backfill.py [--hours 72]
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from src.ingest.airnow import fetch_hours, fetch_sites  # noqa: E402
from src.store import stats, upsert_observations, upsert_sites  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--hours", type=int, default=72)
    args = ap.parse_args()

    end = pd.Timestamp.now("UTC").tz_localize(None).floor("h") - pd.Timedelta(hours=1)
    start = end - pd.Timedelta(hours=args.hours - 1)
    print(f"Backfilling {start:%Y-%m-%d %H}Z → {end:%Y-%m-%d %H}Z")

    obs = fetch_hours(start, end)
    keep = obs[obs["parameter"].isin(["PM2.5", "OZONE"])]
    n = upsert_observations(keep)
    print(f"Upserted {n} observations")

    sites = fetch_sites(state="NY", active_only=True)
    upsert_sites(sites)
    print(f"Stored {sites['aqsid'].nunique()} site records")
    print("Store:", stats())


if __name__ == "__main__":
    main()
