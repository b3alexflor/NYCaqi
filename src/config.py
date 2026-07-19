"""Project-wide constants for the New York regional climate analysis."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = ROOT / "data"
AOI_DIR = ROOT / "aoi"

STATE_NAME = "New York"
STATE_ABBR = "NY"
STATE_FIPS = "36"

# ── Points of interest (no monitor on-site; AQI estimated from neighbors) ──
POIS = {
    "hells-kitchen": {
        "name": "Hell's Kitchen",
        "lat": 40.7644,
        "lon": -73.9922,
    },
}

# ── Earth Engine dataset IDs ──
S2_SR = "COPERNICUS/S2_SR_HARMONIZED"           # Sentinel-2 L2A, 10 m, 2017→
S2_CLOUD_PROB = "COPERNICUS/S2_CLOUD_PROBABILITY"
ERA5_LAND_DAILY = "ECMWF/ERA5_LAND/DAILY_AGGR"  # ~9 km reanalysis, 1950→
PRISM_DAILY = "OREGONSTATE/PRISM/ANd"           # 4 km CONUS daily (AN81d is deprecated/frozen)
PRISM_MONTHLY = "OREGONSTATE/PRISM/ANm"         # 4 km CONUS monthly
DAYMET = "NASA/ORNL/DAYMET_V4"                  # 1 km North America, 1980→
GRIDMET = "IDAHO_EPSCOR/GRIDMET"                # 4 km CONUS met, 1979→
GRIDMET_DROUGHT = "GRIDMET/DROUGHT"             # SPI/SPEI/EDDI/PDSI, 5-day
MODIS_SNOW = "MODIS/061/MOD10A1"                # 500 m daily snow cover
TIGER_STATES = "TIGER/2018/States"
TIGER_COUNTIES = "TIGER/2018/Counties"

# ── REST endpoints (no key required unless noted) ──
AWDB_BASE = "https://wcc.sc.egov.usda.gov/awdbRestApi/services/v1"  # NRCS AWDB
NASS_BASE = "https://quickstats.nass.usda.gov/api"                  # needs NASS_API_KEY
ONI_URL = "https://www.cpc.ncep.noaa.gov/data/indices/oni.ascii.txt"
MEI_URL = "https://psl.noaa.gov/enso/mei/data/meiv2.data"
AIRNOW_FILES = "https://files.airnowtech.org/airnow"  # keyless flat files, hourly + daily
AIRDATA_BASE = "https://aqs.epa.gov/aqsweb/airdata"   # keyless bulk CSVs, 1980→

# ── Sentinel-5P air quality (GEE) ──
S5P_NO2 = "COPERNICUS/S5P/OFFL/L3_NO2"
S5P_AER_AI = "COPERNICUS/S5P/OFFL/L3_AER_AI"
S5P_CO = "COPERNICUS/S5P/OFFL/L3_CO"
S5P_O3 = "COPERNICUS/S5P/OFFL/L3_O3"
