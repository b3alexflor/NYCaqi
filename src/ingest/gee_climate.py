"""Gridded-climate time series over an AOI, reduced to a pandas DataFrame.

Works with any of the collections in src.config (PRISM, Daymet, ERA5-Land,
gridMET, MODIS snow). Spatial mean per image via reduceRegion, pulled
client-side in one getInfo round-trip per call — keep date ranges to a few
years per call for the daily 1 km products.
"""

from __future__ import annotations

import ee
import pandas as pd


def region_series(
    collection_id: str,
    bands: list[str],
    start: str,
    end: str,
    geom: "ee.Geometry",
    scale: float = 4_000,
    reducer: "ee.Reducer | None" = None,
) -> pd.DataFrame:
    """Daily/periodic spatial-mean series of `bands` over `geom`."""
    reducer = reducer or ee.Reducer.mean()
    coll = ee.ImageCollection(collection_id).filterDate(start, end).select(bands)

    def to_feature(img: "ee.Image") -> "ee.Feature":
        stats = img.reduceRegion(
            reducer=reducer, geometry=geom, scale=scale, maxPixels=1e10, bestEffort=True
        )
        return ee.Feature(None, stats).set(
            "date", img.date().format("YYYY-MM-dd")
        )

    fc = ee.FeatureCollection(coll.map(to_feature))
    props = fc.getInfo()["features"]
    rows = [f["properties"] for f in props]
    df = pd.DataFrame(rows)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
        df = df.set_index("date").sort_index()
    return df
