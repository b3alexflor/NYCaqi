"""End-to-end wiring check for the NewYork climate project.

Run from the project root:  venv/bin/python scripts/smoke_test.py
Each check hits the live API; failures print the exception and continue.
"""

from __future__ import annotations

import os
import sys
import traceback
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

RESULTS: list[tuple[str, bool, str]] = []


def check(name):
    def wrap(fn):
        def run():
            try:
                detail = fn() or ""
                RESULTS.append((name, True, detail))
            except Exception as e:
                traceback.print_exc()
                RESULTS.append((name, False, f"{type(e).__name__}: {e}"))

        return run

    return wrap


@check("imports")
def _imports():
    import ee, geopandas, rasterio, xarray, dataretrieval  # noqa: F401
    import pystac_client, planetary_computer  # noqa: F401

    return "core geospatial + STAC stack imports"


@check("earth engine auth")
def _ee():
    from src.gee_init import init_ee, newyork_geom

    init_ee()
    area_km2 = newyork_geom().area(maxError=1000).getInfo() / 1e6
    return f"NY geometry area ≈ {area_km2:,.0f} km² (expect ~141k)"


@check("sentinel-2 via GEE")
def _s2():
    import ee
    from src.ingest.gee_sentinel2 import collection_summary, sentinel2_sr_collection

    albany = ee.Geometry.Point([-73.76, 42.65]).buffer(10_000)
    coll = sentinel2_sr_collection(albany, "2026-05-01", "2026-07-01", max_cloud=60)
    s = collection_summary(coll)
    return f"{s['count']} scenes over Albany, {s.get('first')} → {s.get('last')}"


@check("gridded climate via GEE (PRISM)")
def _prism():
    import ee
    from src.config import PRISM_DAILY
    from src.ingest.gee_climate import region_series

    albany = ee.Geometry.Point([-73.76, 42.65]).buffer(20_000)
    df = region_series(PRISM_DAILY, ["ppt", "tmean"], "2026-06-01", "2026-06-08", albany)
    return f"{len(df)} days of PRISM ppt/tmean, tmean head {df['tmean'].iloc[0]:.1f}°C"


@check("NRCS AWDB stations (NY)")
def _awdb():
    from src.ingest.awdb import get_stations

    df = get_stations(state="NY", active_only=True)
    if "state" in df and not (df["state"] == "NY").all():
        raise AssertionError(f"state filter leaked: {df['state'].unique()[:5]}")
    nets = df["network"].value_counts().to_dict() if "network" in df else "n/a"
    return f"{len(df)} active AWDB stations in NY (expect ~1 SCAN), networks: {nets}"


@check("USGS NWIS (Hudson at Green Island)")
def _nwis():
    from dataretrieval import nwis

    df, _ = nwis.get_dv(
        sites="01358000", parameterCd="00060", start="2026-07-01", end="2026-07-10"
    )
    return f"{len(df)} daily discharge values"


@check("USDA NASS (NY corn acreage count)")
def _nass():
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).resolve().parents[1] / ".env")
    from src.config import NASS_BASE
    from src.ingest.awdb import fetch_json

    data = fetch_json(
        f"{NASS_BASE}/get_counts/",
        {
            "key": os.environ["NASS_API_KEY"],
            "commodity_desc": "CORN",
            "state_alpha": "NY",
            "year": "2025",
            "format": "JSON",
        },
    )
    return f"{data['count']} QuickStats rows available"


@check("AirNow hourly (keyless)")
def _airnow_hourly():
    import pandas as pd

    from src.ingest.airnow import fetch_hourly

    ts = pd.Timestamp.now("UTC").tz_localize(None).floor("h") - pd.Timedelta(hours=2)
    df = fetch_hourly(ts)
    sites = df["aqsid"].nunique()
    params = df["parameter"].value_counts().to_dict()
    return f"{sites} NY sites at {ts:%Y-%m-%d %H}Z, params {params}"


@check("AirNow site metadata (keyless)")
def _airnow_sites():
    from src.ingest.airnow import fetch_sites

    df = fetch_sites(state="NY", active_only=True)
    return f"{df['aqsid'].nunique()} active NY sites, {df['parameter'].nunique()} parameters"


@check("EPA AirData daily AQI (keyless)")
def _airdata():
    from src.ingest.epa_airdata import daily_aqi_by_county

    df = daily_aqi_by_county(2026, state="New York")
    return (
        f"{len(df)} county-days in 2026, {df['county_name'].nunique()} counties, "
        f"through {df['date'].max():%Y-%m-%d}"
    )


@check("Sentinel-5P NO2 via GEE")
def _s5p():
    import ee

    from src.config import S5P_NO2
    from src.gee_init import newyork_geom

    coll = (
        ee.ImageCollection(S5P_NO2)
        .filterBounds(newyork_geom())
        .filterDate("2026-07-01", "2026-07-18")
    )
    return f"{coll.size().getInfo()} scenes over NY July 1-18"


@check("NOAA ENSO (ONI)")
def _oni():
    import requests

    from src.config import ONI_URL

    r = requests.get(ONI_URL, timeout=30)
    r.raise_for_status()
    return f"ONI table fetched, {len(r.text.splitlines())} lines"


if __name__ == "__main__":
    for fn in [v for k, v in list(globals().items()) if callable(v) and k.startswith("_")]:
        fn()

    print("\n" + "=" * 70)
    ok = sum(1 for _, passed, _ in RESULTS if passed)
    for name, passed, detail in RESULTS:
        print(f"  {'PASS' if passed else 'FAIL'}  {name:<38} {detail}")
    print("=" * 70)
    print(f"{ok}/{len(RESULTS)} checks passed")
    sys.exit(0 if ok == len(RESULTS) else 1)
