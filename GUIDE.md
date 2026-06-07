# Starlink Over-State Tracker — User Guide

## What This App Does

Tracks Starlink satellites in real time over any US state using live Two-Line Element (TLE) orbital data and deterministic physics. It shows you:

- **White dots** on the idle map — satellites currently above the selected state before you start a session
- **Purple dots** — satellites directly over your selected state right now
- **Green dots** — satellites that passed through your selected state this session (tracked globally as they orbit away)
- **Orange dots** — satellites over neighboring states that haven't visited your selected state yet

---

## Prerequisites

- Windows 10 or 11
- Python 3.10 or newer — download from [python.org](https://www.python.org/downloads/)
  - During install, check **"Add Python to PATH"** before clicking Install
- A free Space-Track.org account — [register here](https://www.space-track.org/auth/createAccount)

---

## Installation (one-time)

Open **Command Prompt** and run:

```
cd "C:\AI\starlink tracker"
pip install -r requirements.txt
```

---

## Starting the App

```
cd "C:\AI\starlink tracker"
python -m streamlit run app.py
```

Your browser will open automatically at `http://localhost:8501`.

If the browser doesn't open, navigate there manually.

---

## First-Time Setup: Enter Space-Track Credentials

1. Click the **"›"** arrow in the top-left to open the sidebar
2. Enter your **Space-Track email** and **Space-Track password**
3. Click **💾 Save** — credentials are stored on disk and auto-filled every future launch
4. The app will download the full Starlink TLE catalog (~6 000 satellites) and cache it for the day

> **Note:** The TLE cache file is named `.cache_starlink_YYYYMMDD.txt`.  
> It is re-downloaded automatically once per calendar day (UTC).  
> You never need to manage it manually.

### Alternative: Manual TLE Upload

If Space-Track doesn't work, you can manually download TLEs:

1. In your browser visit:  
   `https://celestrak.org/NORAD/elements/gp.php?GROUP=starlink&FORMAT=tle`
2. Save the page as a `.txt` file
3. In the sidebar, use **"Upload TLE file"** to load it

---

## Using the App

### Idle Screen

- Use the **state dropdown** to pick any of the 50 US states
- The map highlights your state in blue with white satellite dots showing what's currently overhead
- The number above the map shows the live count of satellites above the selected state
- Scroll down to see **Previous Sessions** — expandable cards for every past report

### Start Tracking

Click **▶ Start Tracking** to begin a session.

- The map switches to **ESRI satellite imagery** as the base map
- **Purple dots** appear for satellites currently above your state
- **Orange dots** show satellites over neighboring states
- The **"🟣 Live Satellites Above {state}"** table updates every 60 seconds with satellite name, NORAD ID, latitude, and longitude
- The **"🟢 Satellites That Passed Through"** table builds up in real time as satellites enter and exit your state — no need to stop tracking to see it

### Pause / Resume

- **⏸ Pause** — freezes detection and logging; the map stays visible
- **▶ Resume** — continues detection from where it left off

### Stop Tracking

Click **■ Stop** to end the session.

- A full session report is generated and saved to disk as:  
  `{State}_session_report_YYYYMMDD_HHMMSS.md`
- The report shows session start/stop time, total runtime, unique satellite count, and a full pass table
- Click **🔄 New Session** to return to idle and start again

---

## Crash Recovery

If the app is closed, the browser crashes, or the process is killed **before you click Stop**, the session is automatically recovered the next time you start the app:

1. A yellow warning banner appears explaining what happened
2. The report is auto-generated from the data that was logged up to the point of the crash
3. The report is saved to disk with the same timestamp format
4. Click **🔄 New Session** to continue normally

---

## Output Files

| File | Description |
|------|-------------|
| `{State}_active_session.csv` | Live log written during tracking; overwritten each new session |
| `{State}_session_report_YYYYMMDD_HHMMSS.md` | Permanent session report; one per session |
| `.cache_starlink_YYYYMMDD.txt` | Daily TLE cache; auto-managed |
| `.cache_us_states.json` | State boundary GeoJSON; downloaded once |
| `.starlink_credentials.json` | Saved Space-Track login (never committed to git) |
| `.session_active.json` | Crash-recovery sentinel; deleted on clean stop |

---

## Map Color Reference

| Color | Meaning |
|-------|---------|
| ⚪ White | Satellite over selected state (idle screen, before tracking) |
| 🟣 Purple | Satellite directly over selected state right now |
| 🟢 Green | Satellite passed through selected state this session (tracked globally) |
| 🟠 Orange | Satellite over a neighboring state, has not visited selected state this session |

---

## Timezone

All timestamps displayed in the app use **Central Time (CT)**:
- **CDT** (UTC−5) from mid-March through early November
- **CST** (UTC−6) the rest of the year

Internal orbital calculations always use UTC.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `'pip' is not recognized` | Disable App Execution Aliases for python.exe in Windows Settings → Apps → Advanced app settings → App execution aliases |
| `'streamlit' is not recognized` | Use `python -m streamlit run app.py` instead of `streamlit run app.py` |
| `Python was not found` | Re-install Python, making sure "Add Python to PATH" is checked |
| TLE fetch fails | Enter Space-Track.org credentials in sidebar and click 💾 Save |
| Map is blank | Confirm internet connection; state boundaries are downloaded on first run |
| App flickers constantly | Expected behavior is a 60-second refresh cycle; if worse, restart the app |

---

## Regional Neighbor States

When Minnesota is selected, the orange satellite layer covers:

- Minnesota · Wisconsin · South Dakota · North Dakota · Iowa

The neighboring states shown change automatically based on which state you select? **No** — the current version always uses the MN five-state region. A future update will make this dynamic per selected state.
