# AI Prompt — Starlink Over-State Tracker

This file contains the full, up-to-date prompt you can paste into Claude (or any capable LLM) to rebuild or extend this application from scratch.

---

## Master Prompt

Build a complete local Streamlit web application (`app.py` + `requirements.txt`) called **Starlink Over-State Tracker** that tracks Starlink satellites over US states using deterministic orbital mechanics. The app must run fully offline after the initial TLE download.

---

### Technology Stack

- **Python 3.10+**
- `streamlit >= 1.37` — UI framework; use `@st.fragment(run_every="60s")` for auto-refresh
- `skyfield >= 1.48` + `sgp4 >= 2.23` — orbital propagation via `EarthSatellite`, `wgs84.subpoint_of()`
- `shapely >= 2.0` — point-in-polygon tests with `Point.within(polygon)` and `unary_union()`
- `pydeck >= 0.9` — map rendering
- `pandas >= 2.0`, `numpy >= 1.26`, `requests >= 2.31`

---

### TLE Data Sources (priority order)

1. **Daily on-disk cache** — `.cache_starlink_YYYYMMDD.txt`; read instantly, no network needed
2. **Space-Track.org** — US government satellite catalog; free account required; POST login then GET TLEs  
   - Login: `POST https://www.space-track.org/ajaxauth/login` with `identity` + `password`
   - TLEs: `GET https://www.space-track.org/basicspacedata/query/class/gp/OBJECT_NAME/~~STARLINK/format/tle/orderby/NORAD_CAT_ID/emptyresult/show`
   - Return sentinel string `"LOGIN_FAILED"` on bad credentials; raise `RuntimeError` in caller
3. **curl.exe** — Windows built-in; different TLS fingerprint bypasses Cloudflare WAF  
   `curl -s -L --compressed -A "Mozilla/5.0..." --max-time 15 <CELESTRAK_URL>`
4. **urllib** fallback — stdlib, SSL bypass option
5. **Previous day's cache** — any `.cache_starlink_*.txt` found on disk
6. **Sidebar file upload** — manual last resort

If all sources fail, raise `RuntimeError` (do NOT return `[]` — exceptions prevent `@st.cache_data` from caching failures).

---

### Credential Persistence

- Save Space-Track email + password to `.starlink_credentials.json` (JSON, plain text)
- Load and pre-fill sidebar inputs on every app start (`st.session_state` pre-population on first render)
- **💾 Save** button writes to disk; **🗑 Clear** button deletes the file and blanks the fields
- Add `.starlink_credentials.json` to `.gitignore`

---

### State Machine

```
idle → tracking → paused → tracking → stopped → idle
                         ↘ stopped ↗
```

Enforce with `_VALID_TRANSITIONS` dict; show `st.error` on invalid transitions.

Session state keys: `mode`, `selected_state`, `start_timestamp`, `last_log_timestamp`, `session_log`, `report_md`.

---

### Crash Recovery (Session Sentinel)

- On **Start Tracking**: write `.session_active.json` with `{"state": "...", "start_utc": "..."}`.
- On **clean Stop**: delete the sentinel file.
- On **app startup**: check if sentinel exists. If yes:
  - Read state + start time from sentinel
  - Load the active CSV for that state
  - Auto-generate a report using `stop_ts = datetime.now(UTC)`
  - Save the report to disk as `{State}_session_report_YYYYMMDD_HHMMSS.md`
  - Delete sentinel
  - Set `st.session_state.mode = "stopped"` and display the report with a yellow warning banner
- Add `.session_active.json` to `.gitignore`

---

### Map — Idle Screen

Base: **Carto dark tiles** (`map_provider="carto"`, `map_style="dark"`)

Layers:
1. `GeoJsonLayer` — 50 US states, 3-tier coloring:
   - Selected state: vivid blue fill `[88, 166, 255, 180]`, bright white border
   - Regional neighbors (MN + WI + SD + ND + IA): medium blue fill `[50, 100, 180, 90]`
   - All others: muted fill `[20, 35, 55, 45]`
2. `TextLayer` — state name at each polygon centroid; selected state label is larger/brighter
3. `ScatterplotLayer` — **white dots** `[255, 255, 255, 220]` for satellites currently over the selected state (computed live at page render); radius 36 000 m; hover tooltip shows satellite name + NORAD ID

---

### Map — Tracking Screen

Base: **ESRI World Imagery** tile layer (free, no API key)  
`https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}`  
Set `map_provider=None`, `map_style=None` when using TileLayer.

Layers (bottom → top):
1. `TileLayer` — ESRI satellite imagery
2. `GeoJsonLayer` — same 3-tier state coloring as idle
3. `TextLayer` — state name labels
4. `ScatterplotLayer` — satellites, **three color tiers in strict priority order**:
   - 🟣 **Purple** `[160, 32, 240, 230]` r=36 000 — nadir inside selected state right now
   - 🟢 **Green** `[50, 200, 100, 230]` r=32 000 — passed through selected state this session; shown **globally** wherever orbit takes them
   - 🟠 **Orange** `[255, 140, 0, 230]` r=32 000 — currently over regional neighbors, never visited selected state this session
   - All others: skip (do not render)

Legend below map: `🟣 N over {state} | 🟢 N passed through | 🟠 N neighboring states`

Hover tooltip: satellite name, NORAD ID, lat, lon.

---

### Below-Map Tables (always visible during tracking/paused/stopped)

**Table 1 — 🟣 Live Satellites Above {state}**  
Columns: Satellite Name, NORAD ID, Latitude, Longitude  
Shows only satellites with purple dots (currently overhead). Updates every 60 s.

**Table 2 — 🟢 Satellites That Passed Through {state} This Session**  
Columns: Satellite Name, NORAD ID, Entry Timestamp (CT), Entry Latitude, Entry Longitude  
Shows ALL logged passes in real time — no need to click Stop. Grows as new passes are detected.

---

### Pass Logging

- Use `sats_inside_state()` — returns indices of satellites whose nadir falls inside the state polygon
- Log each satellite **once per session** (no re-entry logging by design)
- Write rows to `{State}_active_session.csv` via `csv.DictWriter`
- CSV columns: `Satellite Name`, `NORAD ID`, `Entry Timestamp (UTC ISO-8601)`, `Entry Latitude`, `Entry Longitude`
- Only log during `mode == "tracking"` (not paused)

---

### Session Report

Generated on Stop (and on crash recovery). Markdown format:

```markdown
# Starlink Over-State Session Report: {state}

**Session start:** {CT timestamp}
**Session stop:**  {CT timestamp}
**Total runtime:** X min Y sec
**Unique satellites tracked:** N
**Average satellites per hour:** N.NN

## Captured Passes

| Satellite Name | NORAD ID | Entry Timestamp (CT) | Entry Lat | Entry Lon |
|---|---|---|---|---|
| STARLINK-XXXX | 12345 | 2026-06-07 14:32:10 CDT | 44.9876 | -93.1234 |
```

Saved as `{State}_session_report_YYYYMMDD_HHMMSS.md`.

---

### Previous Sessions Panel (idle screen)

Below the idle map, show a **Previous Sessions** section listing all `*_session_report_*.md` files found in the working directory, **newest first**, each as a `st.expander`:

- Header: **{State}** — {stop date/time in CT} — **N satellites tracked**
- Expanded content: full Markdown report

---

### Sidebar

```
🛰️ TLE Data Source
─────────────────
Option A — Space-Track.org (recommended)
  [email input]
  [password input (masked)]
  [💾 Save]  [🗑 Clear]
  Status caption: "✅ Credentials saved for you@example.com"
               or "⚠️ Not saved yet — click 💾 Save to persist."

ℹ️ Info box: The July 2025 Space-Track notice about removing 'SpaceX
   ephemerides' refers to high-precision trajectory files — NOT TLEs.
   This app uses TLE data, which is still fully available.

─────────────────
Option B — Upload TLE file manually
  [file uploader (.txt / .tle)]

─────────────────
Cache: .cache_starlink_YYYYMMDD.txt
XX min old — 🟢 fresh / 🟡 stale
```

---

### Timezone

- All display times: **America/Chicago** (`ZoneInfo("America/Chicago")`)
- Label as **CDT** when `dst().total_seconds() != 0`, else **CST**
- All orbital math: UTC internally

---

### Metrics Row (during tracking)

Three `metric-card` HTML divs side by side:
1. **Live Count Above {state}** — satellites currently overhead
2. **Unique Passes Logged** — total session log length
3. **Session Duration** — `Xm Ys`

---

### Visual Design

Dark console aesthetic:
- App background: `#0d1117`
- Card background: `#161b22`, border `#30363d`
- Metric value: `#58a6ff` (blue), 2.4 rem bold
- Status badges: idle (grey), tracking (green), paused (amber), stopped (red)

Status badges:
- `● IDLE` — grey
- `▶ TRACKING` — green
- `⏸ PAUSED` — amber
- `■ STOPPED` — red

---

### Performance Notes

- ~6 000 Starlink satellites propagate in < 250 ms via vectorised skyfield calls
- `@st.cache_data` on TLE fetch (TTL 6 h) avoids repeated downloads within a session
- `@st.cache_data` on state geometry and centroid computation (never changes)
- `@st.fragment(run_every="60s")` on the live dashboard — reduces full-page re-renders
- Daily on-disk TLE cache means only one network call per UTC day regardless of reruns

---

### Files to Produce

| File | Purpose |
|------|---------|
| `app.py` | Main application (~1 400 lines) |
| `requirements.txt` | Python dependencies |
| `GUIDE.md` | End-user guide (how to install, start, and use the app) |
| `PROMPT.md` | This file — AI prompt to rebuild or extend the app |
| `.gitignore` | Excludes cache, credentials, reports, sentinel, venv |

`.gitignore` must exclude:
```
.cache_us_states.json
.cache_starlink_*.txt
*_active_session.csv
*_session_report_*.md
.starlink_credentials.json
.session_active.json
__pycache__/
*.py[cod]
.venv/
venv/
.streamlit/
```
