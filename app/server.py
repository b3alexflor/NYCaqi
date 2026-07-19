"""FastAPI backend for the NY AQI dashboard.

Run from the project root:
    venv/bin/uvicorn app.server:app --port 8017

Serves the static frontend at / and JSON under /api/. A background task
re-pulls the trailing 6 hours from AirNow every 10 minutes (the feed posts
hourly with ~30-50 min lag and revises recent hours retroactively).
"""

from __future__ import annotations

import asyncio
import math
import os
import sys
import time
from contextlib import asynccontextmanager
from pathlib import Path

import pandas as pd
import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
load_dotenv(ROOT / ".env")

from src import store  # noqa: E402
from src.aqi import category, nowcast_aqi_series, ozone_aqi, pm25_aqi  # noqa: E402
from src.config import POIS  # noqa: E402
from src.ingest.airnow import fetch_hourly, fetch_sites  # noqa: E402

REFRESH_SECONDS = 600
TRAILING_HOURS = 6

state: dict = {"last_refresh": None, "refreshing": False}


def _pull_trailing() -> int:
    """Synchronous ingest of the trailing window; runs in a thread."""
    end = pd.Timestamp.now("UTC").tz_localize(None).floor("h")
    added = 0
    frames = []
    for ts in pd.date_range(end - pd.Timedelta(hours=TRAILING_HOURS), end, freq="h"):
        try:
            frames.append(fetch_hourly(ts))
        except Exception:
            continue
    if frames:
        obs = pd.concat(frames, ignore_index=True)
        added = store.upsert_observations(
            obs[obs["parameter"].isin(["PM2.5", "OZONE"])]
        )
    return added


async def _refresh_loop() -> None:
    while True:
        state["refreshing"] = True
        try:
            await asyncio.to_thread(_pull_trailing)
            state["last_refresh"] = pd.Timestamp.now("UTC").isoformat()
        except Exception as e:  # keep the loop alive on transient failures
            state["last_error"] = repr(e)
        finally:
            state["refreshing"] = False
        await asyncio.sleep(REFRESH_SECONDS)


@asynccontextmanager
async def lifespan(app: FastAPI):
    if not store.SITES_PATH.exists():
        await asyncio.to_thread(
            lambda: store.upsert_sites(fetch_sites(state="NY", active_only=True))
        )
    task = asyncio.create_task(_refresh_loop())
    yield
    task.cancel()


app = FastAPI(title="NY AQI", lifespan=lifespan)


def _aqi_frame(parameter: str, hours: int) -> pd.DataFrame:
    """Per-site hourly NowCast AQI over a trailing window (plus concentration)."""
    raw = store.series(parameter, hours + 12)  # extra lookback for NowCast
    if raw.empty:
        return raw
    cutoff = raw["timestamp_gmt"].max() - pd.Timedelta(hours=hours - 1)
    out = []
    for (aqsid, name), grp in raw.groupby(["aqsid", "site_name"]):
        s = grp.set_index("timestamp_gmt")["value"]
        s = s[~s.index.duplicated(keep="last")]
        full = s.reindex(
            pd.date_range(s.index.min(), s.index.max(), freq="h")
        )
        aqi = nowcast_aqi_series(full, parameter)
        df = pd.DataFrame(
            {"timestamp_gmt": full.index, "value": full.values, "aqi": aqi.values}
        )
        df = df[df["timestamp_gmt"] >= cutoff]
        df["aqsid"] = aqsid
        df["site_name"] = name
        out.append(df)
    return pd.concat(out, ignore_index=True)


GOOGLE_AQ_KEY = os.environ.get("GOOGLE_AQ_API_KEY", "").strip()
_TILE_CACHE: dict[tuple[int, int, int], tuple[float, bytes]] = {}
TILE_TTL_SECONDS = 1800
_google_probe: dict = {"at": 0.0, "ok": False}


def _google_heatmap_ok() -> bool:
    """True only when the key exists AND the API answers — probed every 5 min,
    so enabling the API in the GCP console goes live without a restart."""
    if not GOOGLE_AQ_KEY:
        return False
    if time.time() - _google_probe["at"] < 300:
        return _google_probe["ok"]
    try:
        r = requests.get(
            "https://airquality.googleapis.com/v1/mapTypes/US_AQI/heatmapTiles/0/0/0",
            params={"key": GOOGLE_AQ_KEY},
            timeout=10,
        )
        _google_probe["ok"] = r.status_code == 200
    except requests.RequestException:
        _google_probe["ok"] = False
    _google_probe["at"] = time.time()
    return _google_probe["ok"]


@app.get("/api/heatmap/{z}/{x}/{y}")
def heatmap_tile(z: int, x: int, y: int):
    """Proxy for Google Air Quality heatmap tiles (US_AQI map type).

    The key stays server-side and tiles are cached for 30 minutes, which
    both hides the key from the browser and caps billable tile loads.
    """
    if not GOOGLE_AQ_KEY:
        raise HTTPException(503, "GOOGLE_AQ_API_KEY not set in .env")
    if not (0 <= z <= 16):
        raise HTTPException(400, "zoom out of range")
    cache_key = (z, x, y)
    hit = _TILE_CACHE.get(cache_key)
    if hit and time.time() - hit[0] < TILE_TTL_SECONDS:
        return Response(hit[1], media_type="image/png")
    r = requests.get(
        f"https://airquality.googleapis.com/v1/mapTypes/US_AQI/heatmapTiles/{z}/{x}/{y}",
        params={"key": GOOGLE_AQ_KEY},
        timeout=20,
    )
    if r.status_code != 200:
        raise HTTPException(r.status_code, "google tile fetch failed")
    if len(_TILE_CACHE) > 600:
        _TILE_CACHE.clear()
    _TILE_CACHE[cache_key] = (time.time(), r.content)
    return Response(r.content, media_type="image/png")


_FC_CACHE: dict[str, tuple[float, dict]] = {}
FC_TTL_SECONDS = 1800


def _first_sustained(points: list[dict], threshold: int, sustain: int = 6) -> str | None:
    """First forecast hour where overall AQI holds <= threshold for `sustain` hours.
    A run still open when the horizon ends counts if it reached 3 hours."""
    run: list[dict] = []
    for pt in points:
        if pt["overall_aqi"] is not None and pt["overall_aqi"] <= threshold:
            run.append(pt)
            if len(run) >= sustain:
                return run[0]["t"]
        else:
            run = []
    return run[0]["t"] if len(run) >= 3 else None


@app.get("/api/forecast")
def forecast(poi: str = "hells-kitchen", hours: int = Query(72, ge=12, le=72)):
    """Hourly AQI forecast for a POI from the Google (BreezoMeter) model,
    with estimated clearance times below AQI 100 and 50."""
    if poi not in POIS:
        raise HTTPException(404, f"unknown poi {poi!r}")
    if not GOOGLE_AQ_KEY:
        raise HTTPException(503, "GOOGLE_AQ_API_KEY not set")
    hit = _FC_CACHE.get(poi)
    if hit and time.time() - hit[0] < FC_TTL_SECONDS:
        return hit[1]

    p = POIS[poi]
    start = pd.Timestamp.now("UTC").ceil("h")
    body = {
        "location": {"latitude": p["lat"], "longitude": p["lon"]},
        "period": {
            "startTime": start.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "endTime": (start + pd.Timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%SZ"),
        },
        "extraComputations": ["LOCAL_AQI", "POLLUTANT_CONCENTRATION"],
        "pageSize": 96,
    }
    rows, token = [], None
    for _ in range(6):  # pagination guard
        payload = {**body, **({"pageToken": token} if token else {})}
        r = requests.post(
            "https://airquality.googleapis.com/v1/forecast:lookup",
            params={"key": GOOGLE_AQ_KEY}, json=payload, timeout=30,
        )
        if r.status_code != 200:
            raise HTTPException(r.status_code, f"google forecast failed: {r.text[:200]}")
        data = r.json()
        rows.extend(data.get("hourlyForecasts", []))
        token = data.get("nextPageToken")
        if not token:
            break

    points = []
    for h in rows:
        idx = {i["code"]: i for i in h.get("indexes", [])}
        overall = (idx.get("usa_epa") or idx.get("uaqi") or {}).get("aqi")
        conc = {
            c["code"]: c.get("concentration", {}).get("value")
            for c in h.get("pollutants", [])
        }
        pm25 = conc.get("pm25")
        o3 = conc.get("o3")
        points.append(
            {
                "t": h["dateTime"].rstrip("Z").split(".")[0],
                "overall_aqi": overall,
                "pm25_aqi": pm25_aqi(pm25) if pm25 is not None else None,
                "ozone_aqi": ozone_aqi(o3) if o3 is not None else None,
            }
        )
    points.sort(key=lambda x: x["t"])

    out = {
        "poi": {"key": poi, **p},
        "generated": pd.Timestamp.now("UTC").isoformat(),
        "points": points,
        "clears_below_100": _first_sustained(points, 100),
        "clears_below_50": _first_sustained(points, 50),
        "source": "Google Air Quality API (BreezoMeter model)",
    }
    _FC_CACHE[poi] = (time.time(), out)
    return out


@app.get("/api/meta")
def meta():
    return {**store.stats(), **state, "google_heatmap": _google_heatmap_ok()}


@app.get("/api/sites")
def sites():
    df = store.site_locations()
    return df.to_dict(orient="records")


def _latest_records(parameter: str) -> dict:
    """Most recent NowCast AQI per site, with category and coordinates."""
    frame = _aqi_frame(parameter, hours=3)
    if frame.empty:
        return {"asof": None, "sites": []}
    latest_rows = (
        frame.dropna(subset=["aqi"])
        .sort_values("timestamp_gmt")
        .groupby("aqsid")
        .tail(1)
    )
    locs = store.site_locations().set_index("aqsid")[["lat", "lon"]]
    latest_rows = latest_rows.join(locs, on="aqsid")
    records = []
    for _, r in latest_rows.iterrows():
        cat = category(r["aqi"])
        records.append(
            {
                "aqsid": r["aqsid"],
                "site_name": r["site_name"],
                "timestamp_gmt": r["timestamp_gmt"].isoformat(),
                "value": None if pd.isna(r["value"]) else round(r["value"], 1),
                "aqi": int(r["aqi"]),
                "category": cat["name"],
                "color": cat["color"],
                "lat": None if pd.isna(r["lat"]) else r["lat"],
                "lon": None if pd.isna(r["lon"]) else r["lon"],
            }
        )
    records.sort(key=lambda r: r["aqi"], reverse=True)
    return {"asof": frame["timestamp_gmt"].max().isoformat(), "sites": records}


@app.get("/api/latest")
def latest(parameter: str = Query("PM2.5", pattern="^(PM2\\.5|OZONE)$")):
    return _latest_records(parameter)


def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    )
    return 2 * 6371.0 * math.asin(math.sqrt(a))


@app.get("/api/nearby")
def nearby(
    poi: str = "hells-kitchen",
    parameter: str = Query("PM2.5", pattern="^(PM2\\.5|OZONE)$"),
    k: int = Query(8, ge=1, le=25),
):
    """Nearest monitors to a POI plus an inverse-distance-weighted AQI estimate.

    IDW (power 2) over monitors within 30 km, distance clamped to >=0.5 km;
    falls back to the nearest 3 monitors when fewer than 2 are in range.
    """
    if poi not in POIS:
        raise HTTPException(404, f"unknown poi {poi!r}; known: {list(POIS)}")
    p = POIS[poi]
    data = _latest_records(parameter)
    monitors = [
        {**s, "distance_km": round(_haversine_km(p["lat"], p["lon"], s["lat"], s["lon"]), 1)}
        for s in data["sites"]
        if s["lat"] is not None
    ]
    monitors.sort(key=lambda m: m["distance_km"])

    in_range = [m for m in monitors if m["distance_km"] <= 30.0]
    basis = in_range if len(in_range) >= 2 else monitors[:3]
    estimate = None
    if basis:
        weights = [1.0 / max(m["distance_km"], 0.5) ** 2 for m in basis]
        est_aqi = round(sum(w * m["aqi"] for w, m in zip(weights, basis)) / sum(weights))
        cat = category(est_aqi)
        estimate = {
            "aqi": est_aqi,
            "category": cat["name"],
            "color": cat["color"],
            "n_monitors": len(basis),
            "max_distance_km": basis[-1]["distance_km"],
        }
    return {
        "poi": {"key": poi, **p},
        "asof": data["asof"],
        "estimate": estimate,
        "monitors": monitors[:k],
    }


def _poi_series_entry(poi_key: str, frame: pd.DataFrame) -> dict | None:
    """Virtual per-hour IDW series for a POI, from the full site frame."""
    p = POIS[poi_key]
    locs = store.site_locations().set_index("aqsid")[["lat", "lon"]]
    f = frame.dropna(subset=["aqi"]).join(locs, on="aqsid").dropna(subset=["lat"])
    if f.empty:
        return None
    f = f.copy()
    f["dist"] = [
        _haversine_km(p["lat"], p["lon"], la, lo) for la, lo in zip(f["lat"], f["lon"])
    ]
    points = []
    for ts, grp in f.groupby("timestamp_gmt"):
        basis = grp[grp["dist"] <= 30.0]
        if len(basis) < 2:
            basis = grp.nsmallest(3, "dist")
        if basis.empty:
            continue
        w = 1.0 / basis["dist"].clip(lower=0.5) ** 2
        aqi = round(float((w * basis["aqi"]).sum() / w.sum()))
        vb = basis.dropna(subset=["value"])
        value = None
        if not vb.empty:
            wv = 1.0 / vb["dist"].clip(lower=0.5) ** 2
            value = round(float((wv * vb["value"]).sum() / wv.sum()), 1)
        points.append({"t": ts.isoformat(), "value": value, "aqi": aqi})
    return {
        "aqsid": f"poi:{poi_key}",
        "site_name": f"{p['name']} (est.)",
        "points": points,
    }


@app.get("/api/series")
def series(
    parameter: str = Query("PM2.5", pattern="^(PM2\\.5|OZONE)$"),
    hours: int = Query(72, ge=6, le=24 * 14),
    aqsids: str | None = None,
):
    """Hourly NowCast AQI + concentration series, optionally for chosen sites.

    An aqsid of the form 'poi:<key>' yields a virtual IDW series for that
    point of interest, interpolated per hour from all reporting monitors.
    """
    frame = _aqi_frame(parameter, hours)
    if frame.empty:
        return {"series": []}
    requested = aqsids.split(",") if aqsids else None
    poi_keys = [a[4:] for a in requested or [] if a.startswith("poi:") and a[4:] in POIS]
    full = frame
    if requested:
        frame = frame[frame["aqsid"].isin([a for a in requested if not a.startswith("poi:")])]
    out = [e for e in (_poi_series_entry(k, full) for k in poi_keys) if e]
    for (aqsid, name), grp in frame.groupby(["aqsid", "site_name"]):
        out.append(
            {
                "aqsid": aqsid,
                "site_name": name,
                "points": [
                    {
                        "t": ts.isoformat(),
                        "value": None if pd.isna(v) else round(v, 1),
                        "aqi": None if pd.isna(a) else int(a),
                    }
                    for ts, v, a in zip(
                        grp["timestamp_gmt"], grp["value"], grp["aqi"]
                    )
                ],
            }
        )
    return {"series": out}


@app.post("/api/refresh")
async def refresh():
    added = await asyncio.to_thread(_pull_trailing)
    state["last_refresh"] = pd.Timestamp.now("UTC").isoformat()
    return {"added": added, **store.stats()}


app.mount("/static", StaticFiles(directory=ROOT / "app" / "static"), name="static")


@app.get("/")
def index():
    return FileResponse(ROOT / "app" / "static" / "index.html")
