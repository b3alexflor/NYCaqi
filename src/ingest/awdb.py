"""NRCS AWDB REST client (station discovery + element data).

Ported from the JesseResearch acquisition notebook. One caveat for this
project: SNOTEL ('SNTL') is a western-US network with no New York stations.
New York coverage in AWDB comes from the SCAN network ('SCAN') and
cooperative networks; for deeper NY snow records use NOAA GHCN-D / NOHRSC.
Pass network_cds=None to discover whatever AWDB actually has in-state.
"""

from __future__ import annotations

import time

import pandas as pd
import requests

from src.config import AWDB_BASE


def fetch_json(url, params=None, retries=3, delay=1.0, timeout=60):
    """GET with retry. Returns parsed JSON."""
    for attempt in range(retries):
        try:
            r = requests.get(url, params=params, timeout=timeout)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError):
            if attempt < retries - 1:
                time.sleep(delay * (attempt + 1))
            else:
                raise


def get_stations(
    state: str | None = "NY",
    network_cds: str | None = None,
    elements: str | None = None,
    active_only: bool = True,
    hucs: str | None = None,
) -> pd.DataFrame:
    """Discover AWDB stations. elements e.g. 'WTEQ' (SWE), 'PREC', 'TAVG', 'SMS'.

    The /stations endpoint has no working stateCodes param — it silently
    returns the national list. State filtering goes through the triplet
    wildcard ('*:NY:*'). Verified empirically: NY has 1 active station (SCAN).
    """
    params = {"activeOnly": str(active_only).lower()}
    if state:
        params["stationTriplets"] = f"*:{state}:*"
    if hucs:
        params["hucs"] = hucs
    if network_cds:
        params["networkCds"] = network_cds
    if elements:
        params["elements"] = elements

    raw = fetch_json(f"{AWDB_BASE}/stations", params)
    df = pd.json_normalize(raw)

    col_map = {}
    for col in df.columns:
        cl = col.lower()
        if "triplet" in cl:
            col_map[col] = "triplet"
        elif cl in ("name", "stationname"):
            col_map[col] = "name"
        elif "statecode" in cl or cl == "state":
            col_map[col] = "state"
        elif "networkcode" in cl:
            col_map[col] = "network"
        elif "elevation" in cl:
            col_map[col] = "elevation_ft"
        elif "latitude" in cl:
            col_map[col] = "lat"
        elif "longitude" in cl:
            col_map[col] = "lon"
        elif cl == "huc":
            col_map[col] = "huc"
    return df.rename(columns=col_map)


def parse_awdb(raw) -> pd.DataFrame:
    """Flatten an AWDB /data response into a tidy DataFrame.

    Handles both daily (has 'date' key) and monthly ('month'/'year') formats.
    """
    rows = []
    for station in raw:
        triplet = station.get("stationTriplet", "")
        for element in station.get("data", []):
            elem_code = element.get("stationElement", {}).get("elementCode", "")
            for val in element.get("values", []):
                if "date" in val:
                    date = val["date"]
                elif "month" in val and "year" in val:
                    date = f"{val['year']}-{val['month']:02d}-01"
                else:
                    continue
                rows.append(
                    {
                        "triplet": triplet,
                        "element": elem_code,
                        "date": date,
                        "value": val.get("value"),
                    }
                )
    df = pd.DataFrame(rows)
    if not df.empty:
        df["date"] = pd.to_datetime(df["date"])
        df["value"] = pd.to_numeric(df["value"], errors="coerce")
    return df


def get_data(
    triplets: list[str],
    elements: str,
    begin_date: str,
    end_date: str,
    duration: str = "DAILY",
    batch_size: int = 25,
) -> pd.DataFrame:
    """Pull element data for stations in batches. duration: DAILY | MONTHLY."""
    frames = []
    batches = [triplets[i : i + batch_size] for i in range(0, len(triplets), batch_size)]
    for batch in batches:
        raw = fetch_json(
            f"{AWDB_BASE}/data",
            {
                "stationTriplets": ",".join(batch),
                "elements": elements,
                "duration": duration,
                "beginDate": begin_date,
                "endDate": end_date,
            },
            timeout=120,
        )
        frames.append(parse_awdb(raw))
    return pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
