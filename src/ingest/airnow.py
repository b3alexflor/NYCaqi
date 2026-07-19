"""AirNow file-server ingest (keyless, no API signup).

files.airnowtech.org serves near-real-time observations as pipe-delimited
flat files: one HourlyData file per GMT hour, one daily_data summary per
date, and a global monitoring-site metadata file. The archive is browsable
by date back several years. Data are preliminary and unvalidated — use EPA
AQS (or the AirData bulk CSVs in epa_airdata.py) for regulatory-grade
history.

New York filtering: real AQS station IDs are 9 digits with a state-FIPS
prefix ('36' = NY). The feed also carries 12-char State Department IDs
(e.g. '368IRQ010001', Baghdad) that share the '36' prefix — always match
the full 9-digit pattern, never a bare startswith('36').

Verified July 2026: 63 active NY sites in metadata, ~35 reporting per hour.
"""

from __future__ import annotations

import io

import pandas as pd
import requests
from tqdm.auto import tqdm

from src.config import AIRNOW_FILES, STATE_FIPS

HOURLY_COLUMNS = [
    "date", "time_gmt", "aqsid", "site_name", "gmt_offset",
    "parameter", "units", "value", "agency",
]

DAILY_COLUMNS = [
    "date", "aqsid", "site_name", "parameter", "units", "value",
    "averaging_period", "agency",
]

SITE_COLUMNS = [
    "aqsid", "parameter", "site_code", "site_name", "status", "agency_id",
    "agency_name", "epa_region", "lat", "lon", "elevation", "gmt_offset",
    "country", "cmsa_code", "cmsa_name", "msa_code", "msa_name",
    "state_fips", "state", "county_fips", "county_name", "city_code",
    "city_name",
]


def _read_dat(url: str, columns: list[str], timeout: int = 60) -> pd.DataFrame:
    r = requests.get(url, timeout=timeout)
    r.raise_for_status()
    df = pd.read_csv(
        io.StringIO(r.text),
        sep="|",
        names=columns,
        dtype=str,
        header=None,
        encoding_errors="replace",
    )
    return df


def _filter_state(df: pd.DataFrame, state_fips: str) -> pd.DataFrame:
    mask = df["aqsid"].str.fullmatch(rf"{state_fips}\d{{7}}")
    return df[mask.fillna(False)].copy()


def hourly_url(ts: pd.Timestamp) -> str:
    """Archive URL for one GMT hour (works for today as well)."""
    return (
        f"{AIRNOW_FILES}/{ts.year}/{ts:%Y%m%d}/HourlyData_{ts:%Y%m%d%H}.dat"
    )


def fetch_hourly(
    ts: pd.Timestamp, state_fips: str | None = STATE_FIPS
) -> pd.DataFrame:
    """One GMT hour of observations, optionally filtered to a state."""
    df = _read_dat(hourly_url(ts), HOURLY_COLUMNS)
    if state_fips:
        df = _filter_state(df, state_fips)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df["timestamp_gmt"] = pd.to_datetime(
        df["date"] + " " + df["time_gmt"], format="%m/%d/%y %H:%M"
    )
    return df.drop(columns=["date", "time_gmt"])


def fetch_hours(
    start: str | pd.Timestamp,
    end: str | pd.Timestamp,
    state_fips: str | None = STATE_FIPS,
) -> pd.DataFrame:
    """Hourly observations over [start, end] GMT, inclusive. One request
    per hour — a month is ~720 requests, so ranges show a progress bar."""
    hours = pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq="h")
    frames = []
    for ts in tqdm(hours, desc="AirNow hourly"):
        try:
            frames.append(fetch_hourly(ts, state_fips))
        except requests.HTTPError:
            continue  # missing hour in the archive
    return (
        pd.concat(frames, ignore_index=True) if frames else pd.DataFrame()
    )


def fetch_daily(
    date: str | pd.Timestamp, state_fips: str | None = STATE_FIPS
) -> pd.DataFrame:
    """Daily summary (24-hr averages, daily AQI inputs) for one date."""
    d = pd.Timestamp(date)
    url = f"{AIRNOW_FILES}/{d.year}/{d:%Y%m%d}/daily_data.dat"
    df = _read_dat(url, DAILY_COLUMNS)
    if state_fips:
        df = _filter_state(df, state_fips)
    df["value"] = pd.to_numeric(df["value"], errors="coerce")
    df["date"] = pd.to_datetime(df["date"], format="%m/%d/%y")
    return df


def fetch_sites(
    state: str | None = "NY", active_only: bool = True
) -> pd.DataFrame:
    """Monitoring-site metadata (one row per site × parameter)."""
    df = _read_dat(
        f"{AIRNOW_FILES}/today/monitoring_site_locations.dat", SITE_COLUMNS
    )
    if active_only:
        df = df[df["status"] == "Active"]
    if state:
        df = df[(df["state"] == state) & (df["country"] == "US")]
    df = df.copy()
    for col in ("lat", "lon", "elevation"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    return df
