# 🛰️ Starlink Over-State Tracker

> A real-time Streamlit dashboard that tracks SpaceX Starlink satellites over any US state using deterministic orbital mechanics — no third-party APIs, no subscriptions.

![Python](https://img.shields.io/badge/Python-3.10%2B-blue?logo=python&logoColor=white)
![Streamlit](https://img.shields.io/badge/Streamlit-1.37%2B-FF4B4B?logo=streamlit&logoColor=white)
![skyfield](https://img.shields.io/badge/skyfield-1.48%2B-orange)
![License](https://img.shields.io/badge/license-MIT-green)
![Status](https://img.shields.io/badge/status-active-brightgreen)

---

## 📸 Screenshots

| Idle — Live Satellite Count | Active Tracking — 3-Color Overlay |
|---|---|
| ![Idle screen showing live satellite count and highlighted state](./docs/screenshots/idle_map.png) | ![Tracking screen with purple, green and orange satellite dots](./docs/screenshots/tracking_map.png) |

| Live Satellite Tables | Previous Sessions Panel |
|---|---|
| ![Live satellite list below the map](./docs/screenshots/satellite_tables.png) | ![Previous session report cards on idle screen](./docs/screenshots/previous_sessions.png) |

---

## 🏗️ System Architecture

```
┌──────────────────────────────────────────┐
│           User Browser (:8501)           │
└────────────────┬─────────────────────────┘
                 │ WebSocket
┌────────────────▼─────────────────────────┐
│         Streamlit App  (app.py)          │
│  UI Layer · State Machine · Fragment     │
│  ┌─────────────────────────────────────┐ │
│  │  Orbital Engine  (skyfield/sgp4)    │ │
│  │  ~6 000 sats propagated in <250 ms  │ │
│  └──────────────────┬──────────────────┘ │
│  ┌───────────────────▼─────────────────┐ │
│  │  Geometry Engine  (shapely)         │ │
│  │  Point-in-polygon · unary_union     │ │
│  └─────────────────────────────────────┘ │
└────────────────┬─────────────────────────┘
                 │
    ┌────────────┴────────────┐
    │                         │
┌───▼──────────┐    ┌─────────▼──────┐
│  TLE Sources │    │  Local Cache   │
│  Space-Track │    │  YYYYMMDD.txt  │
│  CelesTrak   │    │  us_states.json│
└──────────────┘    └────────────────┘
```

> Full architecture diagram with data-flow: [`docs/ARCHITECTURE.md`](./docs/ARCHITECTURE.md)

---

## ✨ Key Features

- **Real-time orbital propagation** — uses SGP4/SDP4 physics (skyfield + sgp4), not a live API feed
- **3-tier color-coded map**
  - 🟣 **Purple** — satellite directly over the selected state right now
  - 🟢 **Green** — previously passed through the state this session; tracked globally as it orbits
  - 🟠 **Orange** — over a neighboring state, hasn't visited the selected state yet
- **Dynamic neighbor detection** — neighbors update automatically for all 50 states
- **Live satellite tables** — two always-visible tables refresh every 60 s without a full page reload
- **Auto-stop at 2 hours** — sessions end and save automatically
- **Crash recovery** — sentinel file detects unclean exits; report auto-generated on next launch
- **Previous sessions panel** — every past report accessible as an expandable card with satellite count
- **Daily TLE cache** — one network fetch per UTC day regardless of restarts
- **Persistent credentials** — Space-Track login saved to disk; never re-typed
- **Central Time display** — all timestamps shown as CST/CDT for the local timezone

---

## 🛠️ Tech Stack

| Layer | Technology |
|-------|-----------|
| **UI Framework** | [Streamlit](https://streamlit.io/) 1.37+ |
| **Orbital Mechanics** | [skyfield](https://rhodesmill.org/skyfield/) + [sgp4](https://pypi.org/project/sgp4/) |
| **Geometry** | [Shapely](https://shapely.readthedocs.io/) 2.0 |
| **Map Rendering** | [pydeck](https://deckgl.readthedocs.io/) (deck.gl) |
| **Base Maps** | ESRI World Imagery (tracking) · Carto Dark (idle) |
| **Data** | [Space-Track.org](https://www.space-track.org) GP endpoint · [CelesTrak](https://celestrak.org) fallback |
| **State Boundaries** | PublicaMundi / Natural Earth 1:110m GeoJSON |
| **Data Processing** | pandas · NumPy |
| **Language** | Python 3.10+ |

---

## 📋 Prerequisites

- **Python 3.10+** — [python.org/downloads](https://www.python.org/downloads/)
  - ⚠️ Windows: check **"Add python.exe to PATH"** during install
  - ⚠️ Windows: disable the Microsoft Store Python stub in *Settings → App execution aliases*
- **Free Space-Track account** — [space-track.org/auth/createAccount](https://www.space-track.org/auth/createAccount)

---

## ⚙️ Installation

```bash
# 1. Clone the repository
git clone https://github.com/YOUR_USERNAME/starlink-over-state-tracker.git
cd starlink-over-state-tracker

# 2. (Recommended) Create a virtual environment
python -m venv .venv
# Windows:
.venv\Scripts\activate
# macOS / Linux:
source .venv/bin/activate

# 3. Install dependencies
pip install -r requirements.txt

# 4. Copy the environment variable template
cp .env.example .env
# Then open .env and fill in your Space-Track credentials
```

---

## 🚀 How to Run

```bash
python -m streamlit run app.py
```

The app opens automatically at **http://localhost:8501**.

### First-time setup (30 seconds)

1. Click **›** to open the sidebar
2. Enter your **Space-Track email** and **password**
3. Click **💾 Save** — credentials are stored locally and auto-filled from now on
4. The app downloads ~6 000 Starlink TLEs and caches them for the day

### Tracking a state

1. Select any US state from the dropdown
2. Check the live satellite count and white dots on the idle map
3. Click **▶ Start Tracking**
4. Watch purple, green, and orange dots update every 60 seconds
5. Live satellite tables appear below the map in real time
6. Click **■ Stop** to generate the session report, or let the 2-hour auto-stop do it

---

## 📁 Project Structure

```
starlink-over-state-tracker/
├── app.py                  # Main application (~1 500 lines)
├── requirements.txt        # Python dependencies
├── .env.example            # Environment variable template (safe to commit)
├── .gitignore              # Excludes secrets, cache, reports, venv
│
├── docs/
│   ├── ARCHITECTURE.md     # Full system architecture with ASCII diagrams
│   └── screenshots/        # UI screenshots for README
│
├── GUIDE.md                # End-user guide (install, run, features)
└── PROMPT.md               # AI prompt used to build this project
```

**Runtime files** (excluded from git via `.gitignore`):

```
.starlink_credentials.json  # Your saved Space-Track login
.session_active.json        # Crash-recovery sentinel
.cache_starlink_YYYYMMDD.txt # Daily TLE cache
.cache_us_states.json       # State boundary GeoJSON cache
{State}_active_session.csv  # Live session log
{State}_session_report_*.md # Saved session reports
```

---

## 🔐 Security

- Credentials are stored **locally only** in `.starlink_credentials.json` (gitignored)
- The `.env.example` template contains only placeholder values — never real secrets
- No credentials, API keys, or personal data are ever committed to this repository
- See `.gitignore` for the full exclusion list

---

## 🗺️ How It Works

1. **TLE fetch** — Two-Line Element sets are downloaded from Space-Track.org (or CelesTrak as fallback) and cached once per UTC day
2. **Propagation** — Every 60 seconds, all ~6 000 Starlink satellites are propagated to the current UTC time using SGP4 orbital mechanics via skyfield. This takes < 250 ms
3. **Point-in-polygon** — Each satellite's sub-satellite point (nadir) is tested against the selected state's Shapely polygon using a correct geographic boundary
4. **Logging** — First-entry passes are written to a CSV; each satellite logged once per session
5. **Visualization** — pydeck renders color-coded dots on an ESRI satellite base map with full hover tooltips

---

## 📊 Performance

| Operation | Typical Duration |
|-----------|-----------------|
| TLE parse (6 000 sats) | ~80 ms |
| SGP4 propagation (6 000 sats) | ~200 ms |
| Point-in-polygon tests (6 000 sats) | ~50 ms |
| Full refresh cycle | **< 400 ms** |
| Map render (pydeck) | browser-side |

---

## 🛣️ Roadmap

- [ ] Dynamic neighbor radius (configurable km buffer instead of state borders)
- [ ] Pass prediction: show next N satellites due to enter the state
- [ ] Multi-state selection
- [ ] Export session report as PDF
- [ ] Docker / docker-compose for one-command setup

---

## 📄 License

This project is licensed under the **MIT License** — see [LICENSE](./LICENSE) for details.

---

## 🙏 Acknowledgements

- [skyfield](https://rhodesmill.org/skyfield/) by Brandon Rhodes — exceptional orbital mechanics library
- [Space-Track.org](https://www.space-track.org) — US Space Force satellite catalog
- [CelesTrak](https://celestrak.org) by Dr. T.S. Kelso — TLE data pioneer
- [PublicaMundi](https://github.com/PublicaMundi/MappingAPI) — Natural Earth GeoJSON
- [deck.gl](https://deck.gl) — GPU-accelerated map layers via pydeck

---

*Built with Python · Streamlit · skyfield · shapely · pydeck*
