"""Sentinel-2 SR collection builders over the New York AOI.

Ported from cmap's gee_sentinel2 module: SCL-class masking, cloud filter,
median composites. Export plumbing (GCS buckets) intentionally left out —
add it back per-analysis when needed.
"""

from __future__ import annotations

from typing import Any

import ee

from src.config import S2_SR

S2_10M_BANDS = ("B4", "B3", "B2", "B8")
KEEP_SCL_CLASSES = (2, 4, 5, 6, 7)  # dark, veg, bare, water, unclassified


def mask_sentinel2_sr(image: "ee.Image") -> "ee.Image":
    scl = image.select("SCL")
    keep = scl.eq(KEEP_SCL_CLASSES[0])
    for value in KEEP_SCL_CLASSES[1:]:
        keep = keep.Or(scl.eq(value))

    return image.updateMask(keep).copyProperties(
        image,
        [
            "system:time_start",
            "system:index",
            "CLOUDY_PIXEL_PERCENTAGE",
            "MGRS_TILE",
            "SENSING_ORBIT_NUMBER",
        ],
    )


def sentinel2_sr_collection(
    aoi: "ee.Geometry",
    start: str,
    end: str,
    max_cloud: float = 40.0,
) -> "ee.ImageCollection":
    return (
        ee.ImageCollection(S2_SR)
        .filterBounds(aoi)
        .filterDate(start, end)
        .filter(ee.Filter.lte("CLOUDY_PIXEL_PERCENTAGE", max_cloud))
        .map(mask_sentinel2_sr)
    )


def median_composite(
    collection: "ee.ImageCollection", aoi: "ee.Geometry"
) -> "ee.Image":
    return collection.select(S2_10M_BANDS).median().clip(aoi)


def collection_summary(collection: "ee.ImageCollection") -> dict[str, Any]:
    count = int(collection.size().getInfo())
    out: dict[str, Any] = {"count": count}
    if count:
        first_ms = collection.aggregate_min("system:time_start").getInfo()
        last_ms = collection.aggregate_max("system:time_start").getInfo()
        out["first"] = ee.Date(first_ms).format("YYYY-MM-dd").getInfo()
        out["last"] = ee.Date(last_ms).format("YYYY-MM-dd").getInfo()
    return out
