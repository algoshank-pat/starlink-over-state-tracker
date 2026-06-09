# System Architecture

## High-Level Overview

```
┌─────────────────────────────────────────────────────────┐
│                    User Browser                         │
│              http://localhost:8501                      │
└────────────────────────┬────────────────────────────────┘
                         │  WebSocket (Streamlit)
┌────────────────────────▼────────────────────────────────┐
│               Streamlit App  (app.py)                   │
│                                                         │
│  ┌─────────────┐  ┌──────────────┐  ┌───────────────┐  │
│  │  UI Layer   │  │  State       │  │  Fragment     │  │
│  │  Controls   │  │  Machine     │  │  Auto-refresh │  │
│  │  Maps       │  │  idle →      │  │  @60 seconds  │  │
│  │  Tables     │  │  tracking →  │  │               │  │
│  └──────┬──────┘  │  paused →    │  └───────┬───────┘  │
│         │         │  stopped     │          │          │
│         │         └──────────────┘          │          │
│  ┌──────▼──────────────────────────────────▼───────┐   │
│  │              Orbital Engine                     │   │
│  │   skyfield EarthSatellite + sgp4 propagator     │   │
│  │   compute_nadirs_at()  ~6000 sats in <250ms     │   │
│  └──────────────────────┬──────────────────────────┘   │
│                         │                              │
│  ┌──────────────────────▼──────────────────────────┐   │
│  │           Geometry Engine (shapely)             │   │
│  │   Point.within(polygon)  •  unary_union()       │   │
│  │   50-state GeoJSON boundaries                   │   │
│  └──────────────────────┬──────────────────────────┘   │
└─────────────────────────┼───────────────────────────────┘
                          │
        ┌─────────────────┴──────────────────┐
        │                                    │
┌───────▼────────┐                  ┌────────▼───────┐
│  TLE Sources   │                  │  Local Cache   │
│                │                  │                │
│  Space-Track   │                  │  .cache_       │
│  .org (primary)│                  │  starlink_     │
│                │                  │  YYYYMMDD.txt  │
│  CelesTrak     │                  │                │
│  (fallback via │                  │  .cache_       │
│  curl.exe)     │                  │  us_states.    │
│                │                  │  json          │
└────────────────┘                  └────────────────┘
```

## Data Flow

```
Space-Track API ──┐
                  ├──► Daily TLE Cache (.txt) ──► skyfield EarthSatellite[]
CelesTrak API ────┘                                        │
                                                           │ propagate to UTC now
PublicaMundi GeoJSON ──► State Polygons (shapely)          │
                                │                          ▼
                                └──────────► Point-in-Polygon Test
                                                           │
                                               ┌───────────┴───────────┐
                                               │                       │
                                          Inside state?          In neighbor?
                                               │                       │
                                          Purple dot             Orange dot
                                          Log to CSV             (no log)
                                               │
                                    Previously logged?
                                               │
                                          Green dot
                                       (tracked globally)
```

## Component Responsibilities

| Component | File | Responsibility |
|-----------|------|----------------|
| UI / Layout | `app.py` (render_* functions) | All Streamlit widgets, maps, tables |
| State Machine | `app.py` (_transition) | idle → tracking → paused → stopped |
| Orbital Engine | `app.py` (compute_nadirs_at) | SGP4 propagation via skyfield |
| Geometry | `app.py` (sats_inside_state) | Shapely point-in-polygon |
| TLE Fetcher | `app.py` (fetch_starlink_tles) | 5-tier fetch with daily cache |
| Logger | `app.py` (append_to_csv) | CSV pass log, one row per satellite |
| Reporter | `app.py` (generate_report) | Markdown session summary |
| Recovery | `app.py` (_recover_interrupted_session) | Crash-safe sentinel pattern |
| Map | `app.py` (_render_*_map) | pydeck GeoJsonLayer + ScatterplotLayer |
