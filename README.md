# New York Metro Area (I was bored and it was smoggy outside)

New York State regional climate analysis: a wired data-ingestion layer
(satellite, gridded climate, hydrology, agriculture, air quality) plus a
live AQI dashboard with heatmaps and forecasting.

## Setup

```bash
python3.13 -m venv venv
venv/bin/pip install -r requirements.txt
cp .env.example .env   # fill in keys — already done in the local .env
venv/bin/python scripts/smoke_test.py
```

Earth Engine uses the machine-wide interactive auth in `~/.config/earthengine/`
with the cloud project supplied via `GEE_PROJECT_ID` in `.env`. To set up:
`venv/bin/earthengine authenticate`.

## Wired data sources

| Source | Access | Key | Notes |
|---|---|---|---|
| Sentinel-2 L2A | GEE `COPERNICUS/S2_SR_HARMONIZED` | GEE auth | SCL masking in `src/ingest/gee_sentinel2.py` |
| Sentinel-2 (alt) | STAC / Planetary Computer | none | `pystac-client` + `planetary-computer` |
| PRISM / Daymet / ERA5-Land / gridMET | GEE | GEE auth | IDs in `src/config.py`, series helper in `src/ingest/gee_climate.py` |
| MODIS snow cover | GEE `MODIS/061/MOD10A1` | GEE auth | NY snow proxy (no SNOTEL out east) |
| NRCS AWDB (SCAN etc.) | REST | none | `src/ingest/awdb.py`; SNOTEL is West-only — NY has SCAN + coop networks |
| USGS NWIS | `dataretrieval` | none | streamflow, gauges |
| USDA NASS QuickStats | REST | `NASS_API_KEY` | carried over from JesseResearch |
| NOAA ENSO (ONI/MEI) | flat files | none | URLs in `src/config.py` |
| AirNow (AQI, real-time) | flat files | none | `src/ingest/airnow.py`; hourly + daily archive, preliminary data |
| EPA AirData (AQI, history) | bulk CSVs | none | `src/ingest/epa_airdata.py`; QA'd daily AQI/concentrations 1980→ |
| Sentinel-5P (NO2/CO/O3/AAI) | GEE | GEE auth | collection IDs in `src/config.py` |
| Planet Labs | REST | `PLANET_API_KEY` | carried over from cmap |
| Census TIGER | GEE + www2.census.gov | none | state/county geometries |

## AQI dashboard

```bash
venv/bin/python scripts/backfill.py --hours 72   # seed the local store
venv/bin/uvicorn app.server:app --port 8017      # http://localhost:8017
```

FastAPI backend over a parquet + DuckDB store (`data/store/`), refreshing
the trailing 6 hours from AirNow every 10 minutes; the frontend polls every
60 s. AQI is computed locally (`src/aqi.py`): EPA NowCast for PM2.5 (May
2024 breakpoints) and 8-hr means for ozone. API: `/api/latest`,
`/api/series`, `/api/sites`, `/api/nearby`, `/api/forecast`, `/api/meta`,
`/api/heatmap/{z}/{x}/{y}`, `POST /api/refresh`.

With `GOOGLE_AQ_API_KEY` set (Air Quality API enabled on the GCP project),
the maps use Google's BreezoMeter heatmap tiles (proxied + cached 30 min)
and `/api/forecast` serves a 72-h hourly AQI forecast per POI with
sustained-clearance times (below AQI 100 / 50). Without the key both
degrade gracefully: monitor-IDW heatmap, no forecast. Google data is
displayed live but never written into the parquet store (their ToS);
AirNow/EPA data is public domain and archived freely.

## Layout

```
src/
  config.py            # AOI constants, GEE dataset IDs, REST endpoints
  gee_init.py          # ee.Initialize wrapper + NY state/county geometries
  ingest/
    awdb.py            # NRCS AWDB station discovery + element data
    gee_sentinel2.py   # S2 SR collections, SCL masking, composites
    gee_climate.py     # gridded-climate → pandas series over an AOI
aoi/                   # custom GeoJSON AOIs
data/                  # outputs (gitignored)
notebooks/             # analysis notebooks
scripts/smoke_test.py  # live end-to-end wiring check
```

## Caveats

- **AWDB is nearly empty for New York.** Verified against the live API: NY has
  exactly 1 active AWDB station (a SCAN site). The client is kept because the
  wiring is proven (and useful for any western comparison work), but NY
  in-situ climate work should run on NOAA GHCN-Daily / NClimGrid, NOHRSC
  SNODAS for snow, plus MODIS `MOD10A1`. Note the AWDB `/stations` endpoint
  silently ignores `stateCodes` — filter via triplet wildcard (`*:NY:*`),
  which is what `get_stations` now does.
- gridMET covers CONUS including NY; PRISM daily starts 1981, monthly 1895;
  Daymet is 1 km from 1980; ERA5-Land is ~9 km from 1950.
- `GRIDMET/DROUGHT` has SPI/SPEI/EDDI/PDSI at 5-day cadence for drought work.
