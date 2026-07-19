"""EPA AQI computation: NowCast for PM2.5, 8-hr mean for ozone.

PM2.5 breakpoints are the May 2024 revision (Good tops out at 9.0 µg/m³).
Ozone uses the 8-hour breakpoints only; the 1-hour scale that takes over
above 200 ppb is omitted — NY hasn't seen those levels in decades. NowCast
follows EPA's algorithm: 12-hour lookback, weight = min/max clamped to
≥ 0.5, and at least 2 of the most recent 3 hours must be valid.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

# (conc_lo, conc_hi, aqi_lo, aqi_hi)
PM25_BREAKPOINTS = [
    (0.0, 9.0, 0, 50),
    (9.1, 35.4, 51, 100),
    (35.5, 55.4, 101, 150),
    (55.5, 125.4, 151, 200),
    (125.5, 225.4, 201, 300),
    (225.5, 325.4, 301, 500),
]

OZONE8_BREAKPOINTS = [  # ppb
    (0, 54, 0, 50),
    (55, 70, 51, 100),
    (71, 85, 101, 150),
    (86, 105, 151, 200),
    (106, 200, 201, 300),
]

CATEGORIES = [
    (50, "Good", "#00e400"),
    (100, "Moderate", "#ffff00"),
    (150, "Unhealthy for Sensitive Groups", "#ff7e00"),
    (200, "Unhealthy", "#ff0000"),
    (300, "Very Unhealthy", "#8f3f97"),
    (500, "Hazardous", "#7e0023"),
]


def _piecewise(conc: float, table) -> float | None:
    for c_lo, c_hi, i_lo, i_hi in table:
        if c_lo <= conc <= c_hi:
            return round((i_hi - i_lo) / (c_hi - c_lo) * (conc - c_lo) + i_lo)
    if conc > table[-1][1]:
        return 500
    return None


def pm25_aqi(conc_ugm3: float) -> float | None:
    if pd.isna(conc_ugm3) or conc_ugm3 < 0:
        return None
    return _piecewise(np.trunc(conc_ugm3 * 10) / 10, PM25_BREAKPOINTS)


def ozone_aqi(conc_8hr_ppb: float) -> float | None:
    if pd.isna(conc_8hr_ppb) or conc_8hr_ppb < 0:
        return None
    return _piecewise(int(conc_8hr_ppb), OZONE8_BREAKPOINTS)


def category(aqi: float | None) -> dict:
    if aqi is None or pd.isna(aqi):
        return {"name": None, "color": None}
    for ceiling, name, color in CATEGORIES:
        if aqi <= ceiling:
            return {"name": name, "color": color}
    return {"name": "Hazardous", "color": "#7e0023"}


def nowcast_pm25(hourly: pd.Series) -> pd.Series:
    """Rolling NowCast concentration from an hour-indexed PM2.5 series.

    Expects a complete hourly DatetimeIndex (reindex first; gaps as NaN).
    Returns the NowCast concentration per hour, NaN where invalid.
    """
    values = hourly.to_numpy(dtype=float)
    out = np.full(len(values), np.nan)
    for i in range(len(values)):
        window = values[max(0, i - 11) : i + 1][::-1]  # newest first
        if np.isnan(window[:3]).sum() > 1:  # need 2 of last 3 hours
            continue
        valid = window[~np.isnan(window)]
        if len(valid) < 2:
            continue
        w = max(valid.min() / valid.max(), 0.5) if valid.max() > 0 else 1.0
        weights = np.array([w**k for k in range(len(window))])
        mask = ~np.isnan(window)
        out[i] = np.nansum(window[mask] * weights[mask]) / weights[mask].sum()
    return pd.Series(out, index=hourly.index)


def nowcast_aqi_series(hourly: pd.Series, parameter: str) -> pd.Series:
    """Hourly AQI series for one site: NowCast for PM2.5, 8-hr mean for ozone."""
    if parameter.upper().startswith("PM2.5"):
        conc = nowcast_pm25(hourly)
        return conc.map(pm25_aqi)
    if parameter.upper() == "OZONE":
        avg8 = hourly.rolling(8, min_periods=6).mean()
        return avg8.map(ozone_aqi)
    raise ValueError(f"no AQI method for parameter {parameter!r}")
