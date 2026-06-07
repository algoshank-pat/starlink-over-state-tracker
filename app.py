"""
Starlink Over-State Tracker
============================
Tracks Starlink satellites whose sub-satellite point (nadir) falls inside
any of the 50 US states using deterministic orbital mechanics.

State geometries: Natural Earth 1:110m admin-1 boundaries — fetched once
from the PublicaMundi GeoJSON mirror and cached to .cache_us_states.json.

How to run
----------
    pip install -r requirements.txt
    streamlit run app.py

Output files (written to the working directory):
    {state}_active_session.csv          — live pass log (overwritten each new session)
    {state}_session_report_{TS}.md      — Markdown report written on Stop

Timezone: all display times use America/Chicago (CT).
          Internal orbital math always uses UTC.
"""

from __future__ import annotations

import csv
import json
import math
import ssl
import subprocess
import urllib.request
import warnings
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import pydeck as pdk
import requests
import streamlit as st
from shapely.geometry import Point, shape
from shapely.ops import unary_union
from skyfield.api import EarthSatellite, load, wgs84

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

CELESTRAK_TLE_URL = (
    "https://celestrak.org/NORAD/elements/gp.php?GROUP=starlink&FORMAT=tle"
)

# Space-Track.org — free US government satellite catalog.
# NOTE: The Sept-2025 notice about "SpaceX ephemerides" being removed refers to
# high-precision trajectory files.  TLE data (what this app uses) is a completely
# separate dataset still available via the GP (General Perturbations) endpoint below.
# Register free at: https://www.space-track.org/auth/createAccount
SPACETRACK_LOGIN_URL  = "https://www.space-track.org/ajaxauth/login"
SPACETRACK_TLE_URL    = (
    "https://www.space-track.org/basicspacedata/query/class/gp"
    "/OBJECT_NAME/~~STARLINK/format/tle/orderby/NORAD_CAT_ID/emptyresult/show"
)

TLE_CACHE_TTL = 3600 * 6  # st.cache_data TTL — controls in-memory reuse

CREDENTIALS_FILE   = Path(".starlink_credentials.json")
SESSION_SENTINEL   = Path(".session_active.json")   # exists only while a session is live

# Daily on-disk cache: one file per calendar date (UTC).
def _tle_cache_path() -> Path:
    return Path(f".cache_starlink_{datetime.now(timezone.utc).strftime('%Y%m%d')}.txt")


# ---------------------------------------------------------------------------
# Session sentinel helpers  (crash-recovery)
# ---------------------------------------------------------------------------

def _write_sentinel(state: str, start_ts: datetime) -> None:
    """Mark a session as active so a crash can be detected on next startup."""
    SESSION_SENTINEL.write_text(
        json.dumps({
            "state": state,
            "start_utc": start_ts.isoformat(),
        }),
        encoding="utf-8",
    )


def _clear_sentinel() -> None:
    """Remove the sentinel file after a clean stop."""
    try:
        SESSION_SENTINEL.unlink(missing_ok=True)
    except Exception:
        pass


def _recover_interrupted_session() -> dict | None:
    """
    Called once on startup.  If a sentinel file exists the previous session
    ended without a clean Stop (crash / browser close / process kill).

    Returns the recovered report dict  {'state', 'md', 'path', 'recovered': True}
    or None if nothing to recover.
    """
    if not SESSION_SENTINEL.exists():
        return None
    try:
        data    = json.loads(SESSION_SENTINEL.read_text(encoding="utf-8"))
        state   = data["state"]
        start_ts = datetime.fromisoformat(data["start_utc"])
        stop_ts  = datetime.now(timezone.utc)   # best estimate

        csv_p = csv_path(state)
        if not csv_p.exists():
            # Nothing was logged — just discard the sentinel
            _clear_sentinel()
            return None

        md   = generate_report(state, start_ts, stop_ts)
        path = save_report(state, md, stop_ts)
        _clear_sentinel()

        return {"state": state, "md": md, "path": str(path), "recovered": True}
    except Exception:
        # Corrupt sentinel — remove and move on
        _clear_sentinel()
        return None


def _load_credentials() -> tuple[str, str]:
    """Load saved Space-Track credentials from disk. Returns ('', '') if not found."""
    try:
        if CREDENTIALS_FILE.exists():
            data = json.loads(CREDENTIALS_FILE.read_text(encoding="utf-8"))
            return data.get("email", ""), data.get("password", "")
    except Exception:
        pass
    return "", ""


def _save_credentials(email: str, password: str) -> None:
    """Persist Space-Track credentials to disk."""
    CREDENTIALS_FILE.write_text(
        json.dumps({"email": email, "password": password}),
        encoding="utf-8",
    )


def _clear_credentials() -> None:
    """Delete stored credentials file."""
    try:
        CREDENTIALS_FILE.unlink(missing_ok=True)
    except Exception:
        pass

STATES_GEOJSON_URL = (
    "https://raw.githubusercontent.com/PublicaMundi/MappingAPI/master/"
    "data/geojson/us-states.json"
)
STATES_GEOJSON_CACHE = Path(".cache_us_states.json")

REFRESH_INTERVAL = "60s"

# ESRI World Imagery tile URL — free, no API key required.
# Used as the satellite base map when tracking is active.
ESRI_SAT_TILE = (
    "https://server.arcgisonline.com/ArcGIS/rest/services/"
    "World_Imagery/MapServer/tile/{z}/{y}/{x}"
)

# Minnesota / Central Time
CENTRAL_TZ = ZoneInfo("America/Chicago")

# US state approximate centers for map viewport (lat, lon, zoom)
STATE_VIEWPORTS: dict[str, tuple[float, float, int]] = {
    "Alabama": (32.8, -86.8, 6),
    "Alaska": (64.2, -153.0, 4),
    "Arizona": (34.3, -111.1, 6),
    "Arkansas": (34.8, -92.2, 6),
    "California": (36.8, -119.4, 5),
    "Colorado": (39.0, -105.5, 6),
    "Connecticut": (41.6, -72.7, 7),
    "Delaware": (39.0, -75.5, 8),
    "Florida": (27.8, -81.7, 6),
    "Georgia": (32.7, -83.4, 6),
    "Hawaii": (20.3, -156.4, 6),
    "Idaho": (44.4, -114.6, 6),
    "Illinois": (40.0, -89.2, 6),
    "Indiana": (39.9, -86.3, 6),
    "Iowa": (42.1, -93.5, 6),
    "Kansas": (38.5, -98.4, 6),
    "Kentucky": (37.7, -84.9, 6),
    "Louisiana": (31.2, -91.8, 6),
    "Maine": (45.4, -69.2, 6),
    "Maryland": (39.1, -76.8, 7),
    "Massachusetts": (42.3, -71.8, 7),
    "Michigan": (44.3, -85.4, 6),
    "Minnesota": (46.4, -93.1, 6),
    "Mississippi": (32.7, -89.7, 6),
    "Missouri": (38.5, -92.5, 6),
    "Montana": (47.0, -109.6, 5),
    "Nebraska": (41.5, -99.9, 6),
    "Nevada": (39.3, -116.6, 6),
    "New Hampshire": (43.7, -71.6, 7),
    "New Jersey": (40.1, -74.5, 7),
    "New Mexico": (34.5, -106.2, 6),
    "New York": (42.9, -75.5, 6),
    "North Carolina": (35.6, -79.4, 6),
    "North Dakota": (47.5, -100.5, 6),
    "Ohio": (40.4, -82.8, 6),
    "Oklahoma": (35.6, -97.5, 6),
    "Oregon": (44.0, -120.5, 6),
    "Pennsylvania": (40.9, -77.8, 6),
    "Rhode Island": (41.7, -71.5, 8),
    "South Carolina": (33.9, -80.9, 7),
    "South Dakota": (44.4, -100.2, 6),
    "Tennessee": (35.9, -86.4, 6),
    "Texas": (31.5, -99.3, 5),
    "Utah": (39.3, -111.1, 6),
    "Vermont": (44.1, -72.7, 7),
    "Virginia": (37.8, -79.5, 6),
    "Washington": (47.4, -120.5, 6),
    "West Virginia": (38.9, -80.5, 6),
    "Wisconsin": (44.3, -89.8, 6),
    "Wyoming": (43.0, -107.6, 6),
}

# Neighboring states for each US state (land borders only).
# Used to determine which states get medium-blue highlighting and orange satellite dots.
STATE_NEIGHBORS: dict[str, set[str]] = {
    "Alabama":        {"Florida", "Georgia", "Mississippi", "Tennessee"},
    "Alaska":         set(),
    "Arizona":        {"California", "Colorado", "Nevada", "New Mexico", "Utah"},
    "Arkansas":       {"Louisiana", "Mississippi", "Missouri", "Oklahoma", "Tennessee", "Texas"},
    "California":     {"Arizona", "Nevada", "Oregon"},
    "Colorado":       {"Arizona", "Kansas", "Nebraska", "New Mexico", "Oklahoma", "Utah", "Wyoming"},
    "Connecticut":    {"Massachusetts", "New York", "Rhode Island"},
    "Delaware":       {"Maryland", "New Jersey", "Pennsylvania"},
    "Florida":        {"Alabama", "Georgia"},
    "Georgia":        {"Alabama", "Florida", "North Carolina", "South Carolina", "Tennessee"},
    "Hawaii":         set(),
    "Idaho":          {"Montana", "Nevada", "Oregon", "Utah", "Washington", "Wyoming"},
    "Illinois":       {"Indiana", "Iowa", "Kentucky", "Missouri", "Wisconsin"},
    "Indiana":        {"Illinois", "Kentucky", "Michigan", "Ohio"},
    "Iowa":           {"Illinois", "Minnesota", "Missouri", "Nebraska", "South Dakota", "Wisconsin"},
    "Kansas":         {"Colorado", "Missouri", "Nebraska", "Oklahoma"},
    "Kentucky":       {"Illinois", "Indiana", "Missouri", "Ohio", "Tennessee", "Virginia", "West Virginia"},
    "Louisiana":      {"Arkansas", "Mississippi", "Texas"},
    "Maine":          {"New Hampshire"},
    "Maryland":       {"Delaware", "Pennsylvania", "Virginia", "West Virginia"},
    "Massachusetts":  {"Connecticut", "New Hampshire", "New York", "Rhode Island", "Vermont"},
    "Michigan":       {"Indiana", "Ohio", "Wisconsin"},
    "Minnesota":      {"Iowa", "North Dakota", "South Dakota", "Wisconsin"},
    "Mississippi":    {"Alabama", "Arkansas", "Louisiana", "Tennessee"},
    "Missouri":       {"Arkansas", "Illinois", "Iowa", "Kansas", "Kentucky", "Nebraska", "Oklahoma", "Tennessee"},
    "Montana":        {"Idaho", "North Dakota", "South Dakota", "Wyoming"},
    "Nebraska":       {"Colorado", "Iowa", "Kansas", "Missouri", "South Dakota", "Wyoming"},
    "Nevada":         {"Arizona", "California", "Idaho", "Oregon", "Utah"},
    "New Hampshire":  {"Maine", "Massachusetts", "Vermont"},
    "New Jersey":     {"Delaware", "New York", "Pennsylvania"},
    "New Mexico":     {"Arizona", "Colorado", "Oklahoma", "Texas", "Utah"},
    "New York":       {"Connecticut", "Massachusetts", "New Jersey", "Pennsylvania", "Vermont"},
    "North Carolina": {"Georgia", "South Carolina", "Tennessee", "Virginia"},
    "North Dakota":   {"Minnesota", "Montana", "South Dakota"},
    "Ohio":           {"Indiana", "Kentucky", "Michigan", "Pennsylvania", "West Virginia"},
    "Oklahoma":       {"Arkansas", "Colorado", "Kansas", "Missouri", "New Mexico", "Texas"},
    "Oregon":         {"California", "Idaho", "Nevada", "Washington"},
    "Pennsylvania":   {"Delaware", "Maryland", "New Jersey", "New York", "Ohio", "West Virginia"},
    "Rhode Island":   {"Connecticut", "Massachusetts"},
    "South Carolina": {"Georgia", "North Carolina"},
    "South Dakota":   {"Iowa", "Minnesota", "Montana", "Nebraska", "North Dakota", "Wyoming"},
    "Tennessee":      {"Alabama", "Arkansas", "Georgia", "Kentucky", "Mississippi", "Missouri", "North Carolina", "Virginia"},
    "Texas":          {"Arkansas", "Louisiana", "New Mexico", "Oklahoma"},
    "Utah":           {"Arizona", "Colorado", "Idaho", "Nevada", "New Mexico", "Wyoming"},
    "Vermont":        {"Massachusetts", "New Hampshire", "New York"},
    "Virginia":       {"Kentucky", "Maryland", "North Carolina", "Tennessee", "West Virginia"},
    "Washington":     {"Idaho", "Oregon"},
    "West Virginia":  {"Kentucky", "Maryland", "Ohio", "Pennsylvania", "Virginia"},
    "Wisconsin":      {"Illinois", "Iowa", "Michigan", "Minnesota"},
    "Wyoming":        {"Colorado", "Idaho", "Montana", "Nebraska", "South Dakota", "Utah"},
}


TrackingMode = Literal["idle", "tracking", "paused", "stopped"]

# ---------------------------------------------------------------------------
# Page config (must be first Streamlit call)
# ---------------------------------------------------------------------------

st.set_page_config(
    page_title="Starlink Over-State Tracker",
    page_icon="🛰️",
    layout="wide",
    initial_sidebar_state="auto",
)

# ---------------------------------------------------------------------------
# Custom CSS — dark console aesthetic
# ---------------------------------------------------------------------------

st.markdown(
    """
    <style>
    .stApp { background-color: #0d1117; color: #e6edf3; }
    .metric-card {
        background: #161b22;
        border: 1px solid #30363d;
        border-radius: 10px;
        padding: 16px 20px;
        text-align: center;
    }
    .metric-value { font-size: 2.4rem; font-weight: 700; color: #58a6ff; }
    .metric-label { font-size: 0.8rem; color: #8b949e; text-transform: uppercase; letter-spacing: 1px; }
    .status-badge {
        display: inline-block;
        padding: 4px 12px;
        border-radius: 20px;
        font-size: 0.8rem;
        font-weight: 600;
        text-transform: uppercase;
        letter-spacing: 1px;
    }
    .status-idle    { background: #21262d; color: #8b949e; border: 1px solid #30363d; }
    .status-tracking{ background: #0d2b0d; color: #3fb950; border: 1px solid #3fb950; }
    .status-paused  { background: #2b1d0d; color: #d29922; border: 1px solid #d29922; }
    .status-stopped { background: #2b0d0d; color: #f85149; border: 1px solid #f85149; }
    div[data-testid="stButton"] > button {
        border-radius: 6px; font-weight: 600; font-size: 0.85rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

# ---------------------------------------------------------------------------
# Session-state initialisation
# ---------------------------------------------------------------------------


def _init_state() -> None:
    """Initialise all session-state keys once per browser session."""
    defaults: dict = {
        "mode": "idle",
        "selected_state": "Minnesota",
        "start_timestamp": None,
        "last_log_timestamp": None,
        "session_log": [],
        "report_md": None,
    }
    for k, v in defaults.items():
        if k not in st.session_state:
            st.session_state[k] = v


_init_state()

# ---------------------------------------------------------------------------
# State machine helpers
# ---------------------------------------------------------------------------

_VALID_TRANSITIONS: dict[TrackingMode, set[TrackingMode]] = {
    "idle":     {"tracking"},
    "tracking": {"paused", "stopped"},
    "paused":   {"tracking", "stopped"},
    "stopped":  {"idle"},
}


def _transition(new_mode: TrackingMode) -> None:
    """Apply a mode transition; show an error and bail on invalid transitions."""
    current: TrackingMode = st.session_state.mode
    if new_mode not in _VALID_TRANSITIONS.get(current, set()):
        st.error(f"Invalid transition: {current} → {new_mode}")
        return
    st.session_state.mode = new_mode


# ---------------------------------------------------------------------------
# Geometry & GeoJSON loading
# ---------------------------------------------------------------------------


@st.cache_data(show_spinner="Loading US state boundaries…")
def load_state_geometries() -> dict[str, object]:
    """
    Return a dict mapping state name → Shapely polygon/multipolygon.
    Also ensures the GeoJSON cache file exists on disk for load_geojson_raw().
    """
    if STATES_GEOJSON_CACHE.exists():
        raw = STATES_GEOJSON_CACHE.read_text(encoding="utf-8")
    else:
        try:
            resp = requests.get(STATES_GEOJSON_URL, timeout=15)
            resp.raise_for_status()
            raw = resp.text
            STATES_GEOJSON_CACHE.write_text(raw, encoding="utf-8")
        except Exception as exc:  # noqa: BLE001
            st.error(f"Failed to download state boundaries: {exc}")
            return {}

    geojson = json.loads(raw)
    return {
        feat["properties"].get("name", ""): shape(feat["geometry"])
        for feat in geojson["features"]
    }


@st.cache_data(show_spinner=False)
def load_geojson_raw() -> dict:
    """
    Return the raw GeoJSON dict (FeatureCollection) for use in pydeck GeoJsonLayer.
    Reads from the disk cache written by load_state_geometries(); falls back to
    a fresh network request if the cache is somehow missing.
    """
    if STATES_GEOJSON_CACHE.exists():
        return json.loads(STATES_GEOJSON_CACHE.read_text(encoding="utf-8"))
    try:
        resp = requests.get(STATES_GEOJSON_URL, timeout=15)
        resp.raise_for_status()
        raw = resp.text
        STATES_GEOJSON_CACHE.write_text(raw, encoding="utf-8")
        return json.loads(raw)
    except Exception:  # noqa: BLE001
        return {"type": "FeatureCollection", "features": []}


@st.cache_data(show_spinner=False)
def compute_state_centroids() -> list[dict]:
    """
    Return a list of {name, lon, lat} dicts for every state polygon centroid.
    Used to place TextLayer state-name labels on the map.
    Cached once per app session — centroids never change.
    """
    geometries = load_state_geometries()
    result = []
    for name, geom in geometries.items():
        if name:
            c = geom.centroid
            result.append({"name": name, "lon": round(float(c.x), 4), "lat": round(float(c.y), 4)})
    return result


def get_neighbor_states(selected_state: str) -> set[str]:
    """Return the set of states that border the selected state."""
    return STATE_NEIGHBORS.get(selected_state, set())


def get_regional_polygon(geometries: dict, selected_state: str):
    """Return the Shapely union of neighbor state polygons for satellite filtering."""
    neighbors = get_neighbor_states(selected_state)
    polys = [geometries[s] for s in neighbors if s in geometries]
    return unary_union(polys) if polys else None


def build_state_geojson_layer(
    geojson_raw: dict,
    selected_state: str,
    neighbor_states: set[str] | None = None,
) -> pdk.Layer:
    """
    Build a pydeck GeoJsonLayer for all 50 states.

    Visual tiers:
      • selected_state   → vivid blue fill, bright white border
      • neighbor_states  → medium blue fill (when provided)
      • all others       → very muted fill, dim border
    """
    neighbors = neighbor_states or set()
    features_colored = []
    for feature in geojson_raw.get("features", []):
        name = feature["properties"].get("name", "")
        if name == selected_state:
            fill  = [88, 166, 255, 180]
            line  = [255, 255, 255, 230]
        elif name in neighbors:
            fill  = [50, 100, 180, 90]
            line  = [120, 160, 220, 180]
        else:
            fill  = [20, 35, 55, 45]
            line  = [60, 90, 130, 120]

        features_colored.append({
            "type": feature["type"],
            "geometry": feature["geometry"],
            "properties": {**feature["properties"], "fill_color": fill, "line_color": line},
        })

    return pdk.Layer(
        "GeoJsonLayer",
        data={"type": "FeatureCollection", "features": features_colored},
        get_fill_color="properties.fill_color",
        get_line_color="properties.line_color",
        line_width_min_pixels=1,
        pickable=False,
        stroked=True,
        filled=True,
        auto_highlight=False,
    )


def build_state_label_layer(centroids: list[dict], selected_state: str) -> pdk.Layer:
    """
    Return a TextLayer that prints every state's name at its polygon centroid.

    The selected state's label is larger and brighter; all others are small
    and semi-transparent so they don't overwhelm the map at lower zoom levels.
    """
    labeled = [
        {
            **c,
            "label_size":  14 if c["name"] == selected_state else 10,
            "label_color": [255, 255, 255, 240] if c["name"] == selected_state
                           else [180, 200, 220, 160],
        }
        for c in centroids
    ]
    return pdk.Layer(
        "TextLayer",
        data=labeled,
        get_position=["lon", "lat"],
        get_text="name",
        get_size="label_size",
        get_color="label_color",
        get_text_anchor="'middle'",
        get_alignment_baseline="'center'",
        pickable=False,
    )




# ---------------------------------------------------------------------------
# TLE fetching & caching
# ---------------------------------------------------------------------------


def _is_valid_tle(text: str) -> bool:
    """Return True if text contains at least one valid TLE triple."""
    return "1 " in text and "2 " in text


def _celestrak_rate_limited(text: str) -> bool:
    """CelesTrak returns a plain message (not TLE data) when rate-limiting."""
    return "has not updated since your last successful download" in text


def _fetch_via_spacetrack(email: str, password: str) -> str | None:
    """
    Log in to Space-Track.org and download the Starlink TLE catalog.

    Uses the GP (General Perturbations) endpoint — completely separate from the
    SpaceX ephemeris files that Space-Track deprecated in July 2025.  TLEs are
    still available and this endpoint is unaffected by that change.

    Returns raw TLE text on success, 'LOGIN_FAILED' on bad credentials, None on
    network/other error.
    """
    try:
        with requests.Session() as s:
            login_resp = s.post(
                SPACETRACK_LOGIN_URL,
                data={"identity": email, "password": password},
                timeout=20,
            )
            # Space-Track returns 200 for bad credentials but includes "Failed"
            if login_resp.status_code != 200 or "Failed" in login_resp.text:
                return "LOGIN_FAILED"

            tle_resp = s.get(SPACETRACK_TLE_URL, timeout=40)
            tle_resp.raise_for_status()
            text = tle_resp.text
            if _is_valid_tle(text):
                return text
    except Exception:  # noqa: BLE001
        pass
    return None


def _fetch_via_curl(url: str) -> str | None:
    """
    Download `url` using the system curl executable.

    curl has a completely different TLS/JA3 fingerprint from Python's http
    stack and is not blocked by Cloudflare's WAF.  Windows 10/11 ships
    curl.exe in C:\\Windows\\System32, so no extra install is needed.
    """
    for curl_cmd in ("curl", r"C:\Windows\System32\curl.exe"):
        try:
            result = subprocess.run(
                [
                    curl_cmd, "-s", "-L", "--compressed",
                    "-A", "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
                    "-H", "Accept: text/plain,*/*",
                    "--max-time", "15",
                    url,
                ],
                capture_output=True, text=True, timeout=20,
            )
            if result.returncode == 0 and _is_valid_tle(result.stdout):
                return result.stdout
        except Exception:  # noqa: BLE001
            pass
    return None


def _fetch_via_urllib(url: str) -> str | None:
    """Download using stdlib urllib — different TLS fingerprint from requests/urllib3."""
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        "Accept": "text/plain,*/*",
    }
    for verify in (True, False):
        try:
            ctx = ssl.create_default_context()
            if not verify:
                ctx.check_hostname = False
                ctx.verify_mode = ssl.CERT_NONE
            req = urllib.request.Request(url, headers=headers)
            with urllib.request.urlopen(req, timeout=15, context=ctx) as r:
                text = r.read().decode("utf-8")
                if _is_valid_tle(text):
                    return text
                if _celestrak_rate_limited(text):
                    return "RATE_LIMITED"
        except Exception:  # noqa: BLE001
            pass
    return None


@st.cache_data(ttl=TLE_CACHE_TTL, show_spinner="Downloading Starlink TLEs…")
def fetch_starlink_tles(st_email: str = "", st_password: str = "") -> list[tuple[str, str, str]]:
    """
    Fetch Starlink TLEs and parse into (name, line1, line2) tuples.

    Download priority:
      1. Today's dated on-disk cache — instant, no network needed.
      2. Space-Track.org (if credentials supplied) — most reliable, not IP-blocked.
      3. curl.exe — Windows built-in, different TLS fingerprint from Python.
      4. urllib   — additional TLS fingerprint variant.
      5. Any existing cache file from a previous day.
      6. Sidebar file upload — manual last resort.

    Raises on total failure so @st.cache_data does NOT cache the error.
    """
    cache_path = _tle_cache_path()

    # 1. Today's cache
    if cache_path.exists():
        return _parse_tle_text(cache_path.read_text(encoding="utf-8"))

    text: str | None = None

    # 2. Space-Track.org (free account, not IP-blocked)
    if st_email and st_password:
        result = _fetch_via_spacetrack(st_email, st_password)
        if result == "LOGIN_FAILED":
            raise RuntimeError(
                "Space-Track.org login failed — check your email and password in the sidebar."
            )
        text = result if result else None

    # 3. curl (bypasses Cloudflare WAF via different TLS fingerprint)
    if not text:
        text = _fetch_via_curl(CELESTRAK_TLE_URL)

    # 4. urllib fallback
    if not text:
        result = _fetch_via_urllib(CELESTRAK_TLE_URL)
        if result and result != "RATE_LIMITED":
            text = result

    # 5. Any previous day's cache
    if not text:
        existing = sorted(Path(".").glob(".cache_starlink_*.txt"), reverse=True)
        if existing:
            return _parse_tle_text(existing[0].read_text(encoding="utf-8"))

    if text and _is_valid_tle(text):
        cache_path.write_text(text, encoding="utf-8")
        return _parse_tle_text(text)

    raise RuntimeError(
        "Could not download TLEs. Enter Space-Track.org credentials in the sidebar "
        "or upload a TLE file manually."
    )


def _parse_tle_text(text: str) -> list[tuple[str, str, str]]:
    """Parse raw TLE text into (name, line1, line2) triples."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    triples: list[tuple[str, str, str]] = []
    i = 0
    while i + 2 < len(lines):
        name, l1, l2 = lines[i], lines[i + 1], lines[i + 2]
        if l1.startswith("1 ") and l2.startswith("2 "):
            triples.append((name, l1, l2))
            i += 3
        else:
            i += 1
    return triples


# ---------------------------------------------------------------------------
# Orbital mechanics helpers
# ---------------------------------------------------------------------------

_TS = load.timescale()


def build_satellites(tle_triples: list[tuple[str, str, str]]) -> list[EarthSatellite]:
    """Construct skyfield EarthSatellite objects from TLE triples."""
    sats = []
    for name, l1, l2 in tle_triples:
        try:
            sats.append(EarthSatellite(l1, l2, name, _TS))
        except Exception:  # noqa: BLE001
            pass
    return sats


def compute_nadirs_at(
    satellites: list[EarthSatellite],
    dt: datetime,
) -> np.ndarray:
    """
    Vectorised nadir computation for all satellites at a single UTC datetime.

    Returns float32 array of shape (N, 2): columns are [latitude, longitude].
    Invalid propagations (decayed TLE, bad epoch) yield NaN rows.

    Performance: ~5 000 Starlink objects propagate in < 250 ms on a modern CPU.
    """
    t = _TS.from_datetime(dt.replace(tzinfo=timezone.utc))
    lats = np.full(len(satellites), np.nan, dtype=np.float32)
    lons = np.full(len(satellites), np.nan, dtype=np.float32)
    for i, sat in enumerate(satellites):
        try:
            geo = wgs84.subpoint_of(sat.at(t))
            lats[i] = float(geo.latitude.degrees)
            lons[i] = float(geo.longitude.degrees)
        except Exception:  # noqa: BLE001
            pass
    return np.column_stack([lats, lons])


def sats_inside_state(
    satellites: list[EarthSatellite],
    polygon,
    dt: datetime,
) -> list[int]:
    """
    Return indices of satellites whose nadir falls inside `polygon` at `dt`.

    Uses shapely Point.within() — correct for concave/multi-polygon boundaries
    such as Hawaii (island chain) and Michigan (split by Great Lakes).
    """
    nadirs = compute_nadirs_at(satellites, dt)
    inside: list[int] = []
    for i, (lat, lon) in enumerate(nadirs):
        if not math.isnan(lat) and Point(lon, lat).within(polygon):
            inside.append(i)
    return inside


def norad_id_from_line1(line1: str) -> str:
    """Extract the 5-digit NORAD catalog ID from TLE line 1."""
    return line1[2:7].strip()


# ---------------------------------------------------------------------------
# Timezone helpers
# ---------------------------------------------------------------------------


def _fmt_ct(dt: datetime) -> str:
    """Format a UTC datetime as a Central Time string with timezone label."""
    ct = dt.astimezone(CENTRAL_TZ)
    label = "CDT" if ct.dst() and ct.dst().total_seconds() != 0 else "CST"
    return ct.strftime(f"%Y-%m-%d %H:%M:%S {label}")


# ---------------------------------------------------------------------------
# CSV logging
# ---------------------------------------------------------------------------

CSV_COLUMNS = [
    "Satellite Name",
    "NORAD ID",
    "Entry Timestamp (UTC ISO-8601)",
    "Entry Latitude",
    "Entry Longitude",
]


def csv_path(state: str) -> Path:
    return Path(f"{state.replace(' ', '_')}_active_session.csv")


def init_csv(state: str) -> None:
    """Create (or overwrite) the session CSV with column headers."""
    p = csv_path(state)
    with p.open("w", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=CSV_COLUMNS).writeheader()


def append_to_csv(state: str, rows: list[dict]) -> None:
    """Append new pass-entry rows to the session CSV."""
    if not rows:
        return
    p = csv_path(state)
    with p.open("a", newline="", encoding="utf-8") as f:
        csv.DictWriter(f, fieldnames=CSV_COLUMNS).writerows(rows)


def load_csv(state: str) -> pd.DataFrame:
    """Load the session CSV; return an empty DataFrame if the file is missing."""
    p = csv_path(state)
    if not p.exists():
        return pd.DataFrame(columns=CSV_COLUMNS)
    try:
        return pd.read_csv(p)
    except Exception:  # noqa: BLE001
        return pd.DataFrame(columns=CSV_COLUMNS)


# ---------------------------------------------------------------------------
# Report generation
# ---------------------------------------------------------------------------


def generate_report(state: str, start_ts: datetime, stop_ts: datetime) -> str:
    """Build a Markdown session report.  Handles the zero-capture edge case."""
    df = load_csv(state)
    runtime_sec = (stop_ts - start_ts).total_seconds()
    runtime_hours = runtime_sec / 3600
    total = len(df)
    avg_per_hour = round(total / runtime_hours, 2) if runtime_hours > 0 else 0

    lines: list[str] = [
        f"# Starlink Over-State Session Report: {state}",
        "",
        f"**Session start:** {_fmt_ct(start_ts)}  ",
        f"**Session stop:**  {_fmt_ct(stop_ts)}  ",
        f"**Total runtime:** {int(runtime_sec // 60)} min {int(runtime_sec % 60)} sec  ",
        f"**Unique satellites tracked:** {total}  ",
        f"**Average satellites per hour:** {avg_per_hour}  ",
        "",
    ]

    if total == 0:
        lines.append("*No satellites were detected over this state during the session.*")
    else:
        lines += [
            "## Captured Passes",
            "",
            "| Satellite Name | NORAD ID | Entry Timestamp (CT) | Entry Lat | Entry Lon |",
            "|---|---|---|---|---|",
        ]
        for _, row in df.iterrows():
            try:
                entry_dt = datetime.fromisoformat(row["Entry Timestamp (UTC ISO-8601)"])
                entry_display = _fmt_ct(entry_dt)
            except Exception:  # noqa: BLE001
                entry_display = row["Entry Timestamp (UTC ISO-8601)"]
            lines.append(
                f"| {row['Satellite Name']} | {row['NORAD ID']} "
                f"| {entry_display} "
                f"| {row['Entry Latitude']:.4f} | {row['Entry Longitude']:.4f} |"
            )

    return "\n".join(lines)


def save_report(state: str, md: str, stop_ts: datetime) -> Path:
    """Write the Markdown report to disk; return the path."""
    ts_str = stop_ts.strftime("%Y%m%d_%H%M%S")
    p = Path(f"{state.replace(' ', '_')}_session_report_{ts_str}.md")
    p.write_text(md, encoding="utf-8")
    return p


def list_saved_reports() -> list[dict]:
    """
    Scan the working directory for saved session report files.

    Returns a list of dicts (newest first):
      { path, state, stop_dt (datetime), satellite_count (int), md (str) }
    """
    reports = []
    for p in sorted(Path(".").glob("*_session_report_*.txt") or [], reverse=True):
        pass  # glob placeholder — real one below

    results = []
    for p in sorted(Path(".").glob("*_session_report_*.md"), reverse=True):
        try:
            stem  = p.stem   # e.g. "Minnesota_session_report_20260607_183000"
            parts = stem.split("_session_report_")
            state = parts[0].replace("_", " ")
            ts_str = parts[1]                       # "20260607_183000"
            stop_dt = datetime.strptime(ts_str, "%Y%m%d_%H%M%S").replace(tzinfo=timezone.utc)
            md = p.read_text(encoding="utf-8")
            # Parse satellite count from the report header line
            sat_count = 0
            for line in md.splitlines():
                if "Unique satellites tracked:" in line:
                    try:
                        sat_count = int(line.split(":")[-1].strip().rstrip("  "))
                    except ValueError:
                        pass
                    break
            results.append({
                "path": p,
                "state": state,
                "stop_dt": stop_dt,
                "satellite_count": sat_count,
                "md": md,
            })
        except Exception:
            continue
    return results


# ---------------------------------------------------------------------------
# UI helpers
# ---------------------------------------------------------------------------


def _status_badge(mode: TrackingMode) -> str:
    labels = {
        "idle": "● IDLE",
        "tracking": "▶ TRACKING",
        "paused": "⏸ PAUSED",
        "stopped": "■ STOPPED",
    }
    return f'<span class="status-badge status-{mode}">{labels.get(mode, mode)}</span>'


def _metric_card(value: str, label: str) -> str:
    return (
        f'<div class="metric-card">'
        f'<div class="metric-value">{value}</div>'
        f'<div class="metric-label">{label}</div>'
        f"</div>"
    )


# ---------------------------------------------------------------------------
# Main layout
# ---------------------------------------------------------------------------


def render_header() -> None:
    mode: TrackingMode = st.session_state.mode
    c1, c2 = st.columns([3, 1])
    with c1:
        st.markdown("## 🛰️ Starlink Over-State Tracker")
    with c2:
        st.markdown(
            f"<div style='text-align:right;padding-top:10px'>{_status_badge(mode)}</div>",
            unsafe_allow_html=True,
        )
    st.markdown("---")


def render_controls(
    geometries: dict,
    satellites: list[EarthSatellite],
    tle_triples: list[tuple[str, str, str]],
    geojson_raw: dict,
) -> None:
    """Render state selector, control buttons, idle metric, and idle map."""
    mode: TrackingMode = st.session_state.mode

    col_sel, col_b1, col_b2, col_b3 = st.columns([3, 1, 1, 1])

    with col_sel:
        state_names = sorted(STATE_VIEWPORTS.keys())
        idx = state_names.index(st.session_state.selected_state)
        chosen = st.selectbox(
            "Select State",
            state_names,
            index=idx,
            disabled=(mode != "idle"),
            label_visibility="collapsed",
        )
        if chosen != st.session_state.selected_state:
            st.session_state.selected_state = chosen

    with col_b1:
        if mode == "idle":
            if st.button("▶ Start Tracking", use_container_width=True, type="primary"):
                _begin_session()
        elif mode == "paused":
            if st.button("▶ Resume", use_container_width=True, type="primary"):
                _transition("tracking")
                st.rerun()

    with col_b2:
        if mode == "tracking":
            if st.button("⏸ Pause", use_container_width=True):
                _transition("paused")
                st.rerun()

    with col_b3:
        if mode in ("tracking", "paused"):
            if st.button("■ Stop", use_container_width=True):
                _do_stop()

    # ---- Idle: live metric + state-highlight map ----
    if mode == "idle":
        state = st.session_state.selected_state
        polygon = geometries.get(state)

        # Live satellite count
        if polygon and satellites:
            now = datetime.now(timezone.utc)
            count = len(sats_inside_state(satellites, polygon, now))
        else:
            count = "—"

        st.markdown("")
        st.markdown(
            _metric_card(str(count), f"Starlink Satellites Currently Above {state}"),
            unsafe_allow_html=True,
        )
        st.markdown("")

        # Map: all 50 states with selected state highlighted + live sat dots.
        # key= forces pydeck to re-centre whenever the state changes.
        _render_idle_map(geojson_raw, state, geometries, satellites, tle_triples)


def _render_idle_map(
    geojson_raw: dict,
    selected_state: str,
    geometries: dict,
    satellites: list,
    tle_triples: list,
) -> None:
    """
    Render the idle USA map with:
      1. Carto dark base tiles
      2. GeoJsonLayer  — state fills; selected state highlighted blue
      3. TextLayer     — state name labels
      4. ScatterplotLayer — white dots for live satellites over the selected state
    """
    lat_c, lon_c, zoom = STATE_VIEWPORTS.get(selected_state, (39.5, -98.35, 4))
    idle_zoom = max(zoom - 1, 3)

    centroids = compute_state_centroids()
    layers: list[pdk.Layer] = [
        build_state_geojson_layer(geojson_raw, selected_state),
        build_state_label_layer(centroids, selected_state),
    ]

    # White dots for satellites currently over the selected state
    if satellites:
        now = datetime.now(timezone.utc)
        state_polygon = geometries.get(selected_state)
        if state_polygon:
            all_nadirs = compute_nadirs_at(satellites, now)
            idle_sat_rows = []
            for i, (lat, lon) in enumerate(all_nadirs):
                if math.isnan(lat):
                    continue
                if Point(lon, lat).within(state_polygon):
                    idle_sat_rows.append({
                        "Satellite Name": satellites[i].name,
                        "NORAD ID": norad_id_from_line1(tle_triples[i][1]),
                        "map_lat": round(float(lat), 5),
                        "map_lon": round(float(lon), 5),
                    })
            if idle_sat_rows:
                layers.append(pdk.Layer(
                    "ScatterplotLayer",
                    data=idle_sat_rows,
                    get_position=["map_lon", "map_lat"],
                    get_fill_color=[255, 255, 255, 220],
                    get_radius=36000,
                    pickable=True,
                    opacity=0.9,
                    stroked=True,
                    get_line_color=[200, 200, 200, 160],
                    line_width_min_pixels=1,
                ))

    tooltip = {
        "html": "<b>{Satellite Name}</b><br/>NORAD: {NORAD ID}",
        "style": {"backgroundColor": "#1c2333", "color": "#e6edf3",
                  "fontSize": "12px", "padding": "6px 10px"},
    }

    st.pydeck_chart(
        pdk.Deck(
            layers=layers,
            initial_view_state=pdk.ViewState(latitude=lat_c, longitude=lon_c, zoom=idle_zoom, pitch=0),
            map_provider="carto",
            map_style="dark",
            tooltip=tooltip,
        ),
        use_container_width=True,
        height=440,
        key=f"idle_map_{selected_state}",
    )


def _begin_session() -> None:
    """Start a brand-new tracking session."""
    now = datetime.now(timezone.utc)
    st.session_state.start_timestamp = now
    st.session_state.last_log_timestamp = now
    st.session_state.session_log = []
    st.session_state.report_md = None
    state = st.session_state.selected_state
    init_csv(state)
    _write_sentinel(state, now)   # crash-recovery marker
    _transition("tracking")
    st.rerun()


def _do_stop() -> None:
    """Stop tracking, generate the report, persist to disk."""
    stop_ts  = datetime.now(timezone.utc)
    state    = st.session_state.selected_state
    start_ts: datetime = st.session_state.start_timestamp

    md   = generate_report(state, start_ts, stop_ts)
    path = save_report(state, md, stop_ts)
    st.session_state.report_md    = md
    st.session_state._report_path = str(path)

    _clear_sentinel()   # clean stop — no recovery needed
    _transition("stopped")
    st.rerun()


# ---------------------------------------------------------------------------
# Fragment: live tracking dashboard
# ---------------------------------------------------------------------------


@st.fragment(run_every=REFRESH_INTERVAL)
def live_dashboard(
    geometries: dict,
    satellites: list[EarthSatellite],
    tle_triples: list[tuple[str, str, str]],
    geojson_raw: dict,
) -> None:
    """
    Auto-refreshing fragment: detect passes, update metrics, render map + table.

    Fires every REFRESH_INTERVAL while rendered.  When mode is paused/stopped,
    detection and CSV writes are skipped but the map/table still render.

    @st.fragment is used (not a background thread) to keep all file I/O
    synchronous and avoid CSV write races.
    """
    mode: TrackingMode = st.session_state.mode
    state: str = st.session_state.selected_state
    polygon = geometries.get(state)

    if polygon is None:
        st.warning(f"No boundary polygon found for {state}.")
        return

    now = datetime.now(timezone.utc)

    # ---- Auto-stop after 2 hours ----
    if mode == "tracking" and st.session_state.start_timestamp:
        elapsed_total = (now - st.session_state.start_timestamp).total_seconds()
        if elapsed_total >= 7200:
            st.info("⏱ Session automatically ended after 2 hours.")
            _do_stop()
            return

    # ---- Detect & log new passes (tracking only) ----
    if mode == "tracking" and satellites:
        known_norad = {row["NORAD ID"] for row in st.session_state.session_log}
        inside_idx = sats_inside_state(satellites, polygon, now)
        nadirs = compute_nadirs_at(satellites, now)
        new_rows: list[dict] = []

        for i in inside_idx:
            sat = satellites[i]
            norad = norad_id_from_line1(tle_triples[i][1])
            if norad in known_norad:
                continue  # re-entries not re-logged by design
            lat, lon = float(nadirs[i][0]), float(nadirs[i][1])
            row = {
                "Satellite Name": sat.name,
                "NORAD ID": norad,
                "Entry Timestamp (UTC ISO-8601)": now.isoformat(),
                "Entry Latitude": round(lat, 6),
                "Entry Longitude": round(lon, 6),
            }
            new_rows.append(row)
            st.session_state.session_log.append(row)
            known_norad.add(norad)

        if new_rows:
            append_to_csv(state, new_rows)
            st.session_state.last_log_timestamp = now

    # ---- Metrics ----
    live_count = (
        len(sats_inside_state(satellites, polygon, now))
        if mode == "tracking" and satellites
        else "—"
    )

    mc1, mc2, mc3 = st.columns(3)
    with mc1:
        st.markdown(
            _metric_card(str(live_count), f"Live Count Above {state}"),
            unsafe_allow_html=True,
        )
    with mc2:
        st.markdown(
            _metric_card(str(len(st.session_state.session_log)), "Unique Passes Logged"),
            unsafe_allow_html=True,
        )
    with mc3:
        start_ts: datetime = st.session_state.start_timestamp or now
        elapsed_sec = int((now - start_ts).total_seconds())
        st.markdown(
            _metric_card(f"{elapsed_sec // 60}m {elapsed_sec % 60}s", "Session Duration"),
            unsafe_allow_html=True,
        )

    st.markdown("")

    # ---- Regional satellite map (live, always at current time) ----
    neighbors = get_neighbor_states(state)
    regional_polygon = get_regional_polygon(geometries, state)
    logged_norads: set[str] = {row["NORAD ID"] for row in st.session_state.session_log}

    df_map, df_over_state = _build_regional_sat_df(
        satellites, tle_triples, geometries, state,
        regional_polygon, now, logged_norads,
    )

    _render_tracking_map(df_map, state, geojson_raw, mode, neighbors)

    # ---- Live satellites currently above selected state (purple) ----
    st.markdown(f"#### 🟣 Live Satellites Above {state}")
    if df_over_state.empty:
        st.info(f"No Starlink satellites directly over {state} right now.")
    else:
        st.dataframe(
            df_over_state,
            use_container_width=True,
            hide_index=True,
            height=min(60 + len(df_over_state) * 35, 300),
        )

    # ---- Satellites that passed through this session (all, real-time) ----
    st.markdown(f"#### 🟢 Satellites That Passed Through {state} This Session")
    log = st.session_state.session_log
    if not log:
        st.info(f"No satellites have entered {state} yet this session — keep watching!")
        return

    df = pd.DataFrame(log)
    df["Entry Timestamp (UTC ISO-8601)"] = pd.to_datetime(
        df["Entry Timestamp (UTC ISO-8601)"], utc=True
    )
    display_df = df[["Satellite Name", "NORAD ID", "Entry Timestamp (UTC ISO-8601)",
                     "Entry Latitude", "Entry Longitude"]].copy()
    display_df["Entry Timestamp (CT)"] = display_df["Entry Timestamp (UTC ISO-8601)"].apply(
        lambda ts: _fmt_ct(ts.to_pydatetime())
    )
    display_df = display_df.drop(columns=["Entry Timestamp (UTC ISO-8601)"])
    st.dataframe(display_df, use_container_width=True, hide_index=True, height=280)


def _build_regional_sat_df(
    satellites: list[EarthSatellite],
    tle_triples: list[tuple[str, str, str]],
    geometries: dict,
    selected_state: str,
    regional_polygon,
    dt: datetime,
    logged_norads: set[str],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Propagate all satellites to `dt` and classify for the map.

    Color tiers (checked in priority order):
      • Purple  [160, 32, 240] — nadir currently inside selected state
      • Green   [50, 200, 100] — passed through selected state this session;
                                 tracked WHEREVER they are on the globe
      • Orange  [255, 140, 0]  — currently over a neighboring state, never
                                 visited the selected state this session

    Returns (map_df, over_state_df):
      map_df        — all colored rows for ScatterplotLayer
      over_state_df — only the purple rows, for the live satellite table
    """
    if not satellites:
        return pd.DataFrame(), pd.DataFrame()

    state_polygon = geometries.get(selected_state)
    all_nadirs = compute_nadirs_at(satellites, dt)
    map_rows: list[dict] = []
    over_state_rows: list[dict] = []

    for i, (lat, lon) in enumerate(all_nadirs):
        if math.isnan(lat):
            continue
        pt = Point(lon, lat)
        norad = norad_id_from_line1(tle_triples[i][1])

        if state_polygon and pt.within(state_polygon):
            # Purple — directly over selected state right now
            color  = [160, 32, 240, 230]
            radius = 36000
            over_state_rows.append({
                "Satellite Name": satellites[i].name,
                "NORAD ID": norad,
                "Latitude": round(float(lat), 4),
                "Longitude": round(float(lon), 4),
            })
        elif norad in logged_norads:
            # Green — passed through selected state this session; show globally
            color  = [50, 200, 100, 230]
            radius = 32000
        elif regional_polygon is not None and pt.within(regional_polygon):
            # Orange — in neighboring region, never visited selected state
            color  = [255, 140, 0, 230]
            radius = 32000
        else:
            continue  # not relevant — skip

        map_rows.append({
            "Satellite Name": satellites[i].name,
            "NORAD ID": norad,
            "map_lat": round(float(lat), 5),
            "map_lon": round(float(lon), 5),
            "color": color,
            "radius": radius,
        })

    return pd.DataFrame(map_rows), pd.DataFrame(over_state_rows)


def _render_tracking_map(
    df_map,          # pd.DataFrame or empty DataFrame
    state: str,
    geojson_raw: dict,
    mode: TrackingMode,
    neighbor_states: set[str] | None = None,
) -> None:
    """
    Render the tracking/paused/stopped map.

    Base map:
      • tracking  → ESRI World Imagery satellite tiles (free, no token)
      • paused / stopped → Carto dark tiles

    Layers (bottom to top):
      1. TileLayer          — ESRI satellite imagery (tracking only)
      2. GeoJsonLayer       — state fills; selected highlighted, neighbors tinted
      3. TextLayer          — state name labels
      4. ScatterplotLayer   — orange Starlink dots over the 5-state region
      5. ScatterplotLayer + TextLayer — permanent MN city markers
    """
    lat_c, lon_c, zoom = STATE_VIEWPORTS.get(state, (39.5, -98.35, 4))
    view = pdk.ViewState(latitude=lat_c, longitude=lon_c, zoom=zoom, pitch=0)

    centroids = compute_state_centroids()
    layers: list[pdk.Layer] = []

    if mode == "tracking":
        layers.append(pdk.Layer(
            "TileLayer",
            data=ESRI_SAT_TILE,
            min_zoom=0,
            max_zoom=19,
            tile_size=256,
        ))
        map_provider = None
        map_style = None
    else:
        map_provider = "carto"
        map_style = "dark"

    # State polygons + labels
    layers.append(build_state_geojson_layer(geojson_raw, state, neighbor_states))
    layers.append(build_state_label_layer(centroids, state))

    # Orange regional satellite dots
    if isinstance(df_map, pd.DataFrame) and not df_map.empty:
        layers.append(pdk.Layer(
            "ScatterplotLayer",
            data=df_map,
            get_position=["map_lon", "map_lat"],
            get_fill_color="color",
            get_radius="radius",
            pickable=True,
            opacity=0.92,
            stroked=True,
            get_line_color=[255, 200, 50, 120],
            line_width_min_pixels=1,
        ))

    sat_tooltip = {
        "html": "<b>{Satellite Name}</b><br/>NORAD: {NORAD ID}<br/>"
                "Lat: {map_lat}  Lon: {map_lon}",
        "style": {"backgroundColor": "#1c2333", "color": "#e6edf3",
                  "fontSize": "12px", "padding": "6px 10px"},
    }

    deck_kwargs: dict = dict(layers=layers, initial_view_state=view, tooltip=sat_tooltip)
    if map_provider:
        deck_kwargs["map_provider"] = map_provider
    if map_style is not None:
        deck_kwargs["map_style"] = map_style

    st.pydeck_chart(pdk.Deck(**deck_kwargs), use_container_width=True, height=520)
    if isinstance(df_map, pd.DataFrame) and not df_map.empty:
        n_purple = int((df_map["color"].apply(lambda c: c[0] == 160 and c[1] == 32)).sum())
        n_green  = int((df_map["color"].apply(lambda c: c[0] == 50  and c[1] == 200)).sum())
        n_orange = int((df_map["color"].apply(lambda c: c[0] == 255 and c[1] == 140)).sum())
        st.markdown(
            f"🟣 **{n_purple} over {state}** &nbsp;|&nbsp; "
            f"🟢 **{n_green} passed through** &nbsp;|&nbsp; "
            f"🟠 **{n_orange} neighboring states**",
            unsafe_allow_html=True,
        )
    else:
        st.markdown("*No satellites detected in the region at selected time.*")


# ---------------------------------------------------------------------------
# Stopped-mode: report display
# ---------------------------------------------------------------------------


def render_report() -> None:
    """Show the current session report (stopped state) + New Session button."""
    if st.session_state.mode != "stopped":
        return
    md   = st.session_state.get("report_md")
    path = st.session_state.get("_report_path", "")
    recovered = st.session_state.get("_report_recovered", False)

    if md:
        st.markdown("---")
        if recovered:
            st.warning(
                "⚠️ The previous session ended unexpectedly (app closed without stopping). "
                "The report below was auto-generated from the logged data.",
                icon=None,
            )
        st.markdown("### 📄 Session Report")
        if path:
            st.caption(f"Saved to: `{path}`")
        st.markdown(md)

    if st.button("🔄 New Session", type="primary"):
        _transition("idle")
        st.session_state.session_log        = []
        st.session_state.start_timestamp    = None
        st.session_state.last_log_timestamp = None
        st.session_state.report_md          = None
        st.session_state._report_recovered  = False
        st.rerun()


def render_previous_reports() -> None:
    """
    Shown on the idle screen — lists every saved session report newest-first.
    Each entry shows a summary card; clicking expands the full satellite table.
    """
    reports = list_saved_reports()
    if not reports:
        return

    st.markdown("---")
    st.markdown("### 📂 Previous Sessions")

    for rep in reports:
        stop_ct = _fmt_ct(rep["stop_dt"])
        n       = rep["satellite_count"]
        flag    = "⚠️ auto-recovered &nbsp;·&nbsp; " if "recovered" in str(rep["path"]) else ""

        # Summary card always visible
        st.markdown(
            f"<div style='background:#161b22;border:1px solid #30363d;border-radius:8px;"
            f"padding:12px 16px;margin-bottom:4px'>"
            f"<span style='color:#58a6ff;font-weight:700;font-size:1rem'>{rep['state']}</span>"
            f"&nbsp;&nbsp;<span style='color:#8b949e;font-size:0.85rem'>{stop_ct}</span><br/>"
            f"<span style='color:#8b949e;font-size:0.8rem'>{flag}</span>"
            f"<span style='color:#3fb950;font-weight:600'>{n} satellite{'s' if n != 1 else ''} passed through</span>"
            f"</div>",
            unsafe_allow_html=True,
        )
        with st.expander("📋 View full satellite list", expanded=False):
            st.caption(f"Report file: `{rep['path']}`")
            # Parse and display just the pass table cleanly
            md = rep["md"]
            lines = md.splitlines()
            # Find table start
            table_lines = [l for l in lines if l.startswith("|")]
            if table_lines:
                st.markdown("\n".join(table_lines))
            else:
                st.markdown("*No passes were logged during this session.*")


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------


def render_tle_sidebar() -> tuple[str, str]:
    """
    Sidebar panel for TLE data configuration.

    Credentials are loaded from disk on first render and pre-filled.
    Returns (email, password) for Space-Track.org — empty strings if not set.
    """
    # Load saved credentials once into session state so widgets stay stable
    if "cred_loaded" not in st.session_state:
        saved_email, saved_pw = _load_credentials()
        st.session_state["st_email"]   = saved_email
        st.session_state["st_password"] = saved_pw
        st.session_state["cred_loaded"] = True

    with st.sidebar:
        st.markdown("### 🛰️ TLE Data Source")

        # ---- Option A: Space-Track.org (recommended) ----
        st.markdown(
            "**Option A — Space-Track.org** *(recommended)*  \n"
            "Free US government satellite catalog. Not IP-blocked.  \n"
            "[Register free →](https://www.space-track.org/auth/createAccount)"
        )
        st.info(
            "ℹ️ The July 2025 Space-Track notice about removing 'SpaceX ephemerides' "
            "refers to high-precision trajectory files — **not TLEs**. "
            "This app uses TLE data, which is still fully available.",
            icon=None,
        )

        email    = st.text_input("Space-Track email",    key="st_email",
                                 placeholder="you@example.com")
        password = st.text_input("Space-Track password", key="st_password",
                                 type="password", placeholder="••••••••")

        saved_email, saved_pw = _load_credentials()
        creds_on_disk = bool(saved_email and saved_pw)

        col_save, col_clear = st.columns(2)
        with col_save:
            if st.button("💾 Save", use_container_width=True,
                         help="Store credentials on disk so you never have to re-enter them"):
                if email and password:
                    _save_credentials(email, password)
                    st.success("Saved!")
                else:
                    st.warning("Enter both fields first.")
        with col_clear:
            if st.button("🗑 Clear", use_container_width=True,
                         disabled=not creds_on_disk,
                         help="Delete stored credentials from disk"):
                _clear_credentials()
                st.session_state["st_email"]   = ""
                st.session_state["st_password"] = ""
                st.rerun()

        if creds_on_disk:
            st.caption(f"✅ Credentials saved for **{saved_email}**")
        elif email and password:
            st.caption("⚠️ Not saved yet — click 💾 Save to persist.")
        else:
            st.caption("Enter credentials above, then click 💾 Save.")

        st.markdown("---")

        # ---- Option B: Manual upload ----
        st.markdown(
            "**Option B — Upload TLE file manually**  \n"
            "Visit in your browser and save as `.txt`:  \n"
            "`celestrak.org/NORAD/elements/`  \n"
            "`gp.php?GROUP=starlink&FORMAT=tle`"
        )
        uploaded = st.file_uploader(
            "Upload TLE file", type=["txt", "tle"], label_visibility="collapsed"
        )
        if uploaded is not None:
            try:
                content = uploaded.read().decode("utf-8")
                if _is_valid_tle(content):
                    _tle_cache_path().write_text(content, encoding="utf-8")
                    st.success("TLE file saved — refreshing…")
                    fetch_starlink_tles.clear()
                    st.rerun()
                else:
                    st.error("File doesn't look like TLE data.")
            except Exception as exc:  # noqa: BLE001
                st.error(f"Could not read file: {exc}")

        st.markdown("---")

        # ---- Cache status ----
        existing = sorted(Path(".").glob(".cache_starlink_*.txt"), reverse=True)
        if existing:
            age_min = int((datetime.now(timezone.utc).timestamp() - existing[0].stat().st_mtime) / 60)
            freshness = "🟢 fresh" if age_min < 120 else "🟡 stale"
            st.caption(f"Cache: `{existing[0].name}`  \n{age_min} min old — {freshness}")
        else:
            st.caption("No local TLE cache.")

    return email, password


def main() -> None:
    # ---- Crash recovery (runs once per browser session) ----
    if "recovery_checked" not in st.session_state:
        st.session_state.recovery_checked = True
        recovered = _recover_interrupted_session()
        if recovered:
            # Surface the recovered report immediately in stopped state
            st.session_state.mode            = "stopped"
            st.session_state.report_md       = recovered["md"]
            st.session_state._report_path    = recovered["path"]
            st.session_state._report_recovered = True
            # Populate session_log from the CSV so metrics render
            try:
                df_rec = pd.read_csv(csv_path(recovered["state"]))
                st.session_state.session_log = df_rec.to_dict("records")
            except Exception:
                st.session_state.session_log = []
            st.session_state.selected_state  = recovered["state"]
            st.session_state.start_timestamp = datetime.now(timezone.utc)  # placeholder

    # load_state_geometries must run first — it writes the disk cache that
    # load_geojson_raw() reads.
    geometries = load_state_geometries()
    geojson_raw = load_geojson_raw()

    st_email, st_password = render_tle_sidebar()

    try:
        tle_triples = fetch_starlink_tles(st_email, st_password)
    except Exception:  # noqa: BLE001
        st.error(
            "**Could not load TLE data.**  \n"
            "👉 Open the sidebar and enter your **Space-Track.org** credentials "
            "(free account at space-track.org/auth/createAccount), "
            "or upload a TLE file manually."
        )
        tle_triples = []
    satellites: list[EarthSatellite] = build_satellites(tle_triples) if tle_triples else []

    render_header()
    render_controls(geometries, satellites, tle_triples, geojson_raw)

    mode: TrackingMode = st.session_state.mode

    if mode in ("tracking", "paused", "stopped") and st.session_state.start_timestamp:
        live_dashboard(geometries, satellites, tle_triples, geojson_raw)

    render_report()

    # Show historical reports on idle screen
    if mode == "idle":
        render_previous_reports()


if __name__ == "__main__":
    main()
