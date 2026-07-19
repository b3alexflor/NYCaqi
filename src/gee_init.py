from __future__ import annotations

import json
import os
from pathlib import Path

import ee
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def init_ee() -> None:
    project = os.environ.get("GEE_PROJECT_ID") or None
    sa = os.environ.get("GEE_SERVICE_ACCOUNT")
    key = os.environ.get("GEE_SERVICE_ACCOUNT_KEY")

    if sa and key:
        key_path = Path(key).expanduser()
        if not key_path.is_absolute():
            key_path = ROOT / key_path

        if key_path.exists():
            creds = ee.ServiceAccountCredentials(sa, str(key_path))
            ee.Initialize(credentials=creds, project=project)
            return

    ee.Initialize(project=project)


def geojson_geom(path: str | Path) -> "ee.Geometry":
    """Load a local GeoJSON file as an Earth Engine geometry."""
    with Path(path).expanduser().open("r", encoding="utf-8") as f:
        obj = json.load(f)

    if obj["type"] == "FeatureCollection":
        features = [ee.Feature(feature) for feature in obj["features"]]
        return ee.FeatureCollection(features).geometry()

    if obj["type"] == "Feature":
        return ee.Feature(obj).geometry()

    return ee.Geometry(obj)


def newyork_geom() -> "ee.Geometry":
    """New York State boundary from Census TIGER."""
    fc = ee.FeatureCollection("TIGER/2018/States")
    return fc.filter(ee.Filter.eq("NAME", "New York")).geometry()


def newyork_counties() -> "ee.FeatureCollection":
    """New York counties (STATEFP 36) from Census TIGER."""
    fc = ee.FeatureCollection("TIGER/2018/Counties")
    return fc.filter(ee.Filter.eq("STATEFP", "36"))
