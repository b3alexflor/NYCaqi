"""EPA AirData pre-generated bulk files (keyless, regulatory-grade).

aqs.epa.gov/aqsweb/airdata serves zipped CSVs of QA'd AQS data with no
authentication: daily AQI by county/CBSA back to 1980, plus daily and
hourly concentrations by parameter. This is the validated counterpart to
the preliminary AirNow feed. Files are cached under data/airdata/.
"""

from __future__ import annotations

import zipfile

import pandas as pd
import requests

from src.config import AIRDATA_BASE, DATA_DIR, STATE_NAME

CACHE_DIR = DATA_DIR / "airdata"


def _cached_download(filename: str) -> "zipfile.Path":
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    path = CACHE_DIR / filename
    if not path.exists():
        r = requests.get(f"{AIRDATA_BASE}/{filename}", timeout=300)
        r.raise_for_status()
        path.write_bytes(r.content)
    zf = zipfile.ZipFile(path)
    inner = zf.namelist()[0]
    return zipfile.Path(zf, inner)


def daily_aqi_by_county(
    year: int, state: str | None = STATE_NAME
) -> pd.DataFrame:
    """Daily county-level AQI (with defining parameter and site)."""
    src = _cached_download(f"daily_aqi_by_county_{year}.zip")
    with src.open() as f:
        df = pd.read_csv(f)
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    if state:
        df = df[df["state_name"] == state].copy()
    df["date"] = pd.to_datetime(df["date"])
    return df


def daily_concentrations(
    parameter_code: str, year: int, state_fips: str = "36"
) -> pd.DataFrame:
    """Daily site-level concentrations for one AQS parameter code.

    Common codes: 88101 PM2.5 FRM, 44201 ozone, 42602 NO2, 42401 SO2.
    Files are large (tens of MB zipped) — cached after first pull.
    """
    src = _cached_download(f"daily_{parameter_code}_{year}.zip")
    with src.open() as f:
        df = pd.read_csv(f, dtype={"State Code": str, "County Code": str})
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    df = df[df["state_code"] == state_fips].copy()
    df["date_local"] = pd.to_datetime(df["date_local"])
    return df
