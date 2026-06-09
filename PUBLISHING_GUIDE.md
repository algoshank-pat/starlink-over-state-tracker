# Publishing to GitHub — Step-by-Step Guide

A complete senior-DevOps checklist for pushing this project as a professional portfolio piece.

---

## STEP 1 — Audit for Hardcoded Secrets

Before touching Git, scan the codebase for anything sensitive.

### Search commands (run in the project folder)

**Windows PowerShell:**
```powershell
# Search for common secret patterns
Select-String -Path "*.py","*.json","*.toml","*.cfg","*.ini" `
  -Pattern "password|secret|api_key|token|credential" `
  -CaseSensitive:$false

# Specifically check app.py for anything that looks like a real value
Select-String -Path "app.py" -Pattern '=\s*"[^"]{8,}"'
```

**What to look for and fix:**

| ❌ Hardcoded (bad) | ✅ From file / env (good) |
|---|---|
| `password = "mypassword123"` | `password = credentials.get("password", "")` |
| `api_key = "sk-abc123..."` | `api_key = os.environ.get("API_KEY", "")` |
| `email = "john@company.com"` | `email = config.get("email", "")` |

### This project's approach
Credentials are loaded from `.starlink_credentials.json` at runtime — that file is in `.gitignore` and never committed. The `app.py` source code contains **no real credentials**.

---

## STEP 2 — Verify .gitignore Is Complete

The `.gitignore` in this repo already excludes:

```
.env                        # real environment variables
.starlink_credentials.json  # Space-Track login
.session_active.json        # crash-recovery sentinel
.cache_starlink_*.txt       # TLE data (large, changes daily)
.cache_us_states.json       # boundary cache
*_active_session.csv        # live session data
*_session_report_*.md       # personal session reports
.venv/ venv/                # virtual environments
__pycache__/                # compiled Python
.streamlit/                 # Streamlit secrets
```

**Double-check nothing sensitive is tracked:**
```powershell
# List every file Git currently tracks
git ls-files

# If you see anything sensitive, stop and follow Step 3 before continuing
```

---

## STEP 3 — If Secrets Were Accidentally Committed (History Scrub)

> ⚠️ Only do this if a real secret is in your Git history. Skip to Step 4 otherwise.

### Option A — BFG Repo Cleaner (recommended, fast)

```powershell
# 1. Download BFG from https://rtyley.github.io/bfg-repo-cleaner/
#    Save bfg.jar to your project folder

# 2. Create a file listing the secrets to remove (one per line)
#    Example: passwords.txt
#    mypassword123
#    sk-abc123def456

# 3. Run BFG (requires Java)
java -jar bfg.jar --replace-text passwords.txt

# 4. Clean up and force-push
git reflog expire --expire=now --all
git gc --prune=now --aggressive
git push --force
```

### Option B — git filter-repo (modern built-in approach)

```powershell
# Install git-filter-repo
pip install git-filter-repo

# Remove a specific file from all history
git filter-repo --path .starlink_credentials.json --invert-paths

# Replace a specific string in all history
git filter-repo --replace-text <(echo "mypassword123==>REMOVED")

# Force push all branches
git push origin --force --all
git push origin --force --tags
```

### After scrubbing
1. Rotate the exposed credential immediately (change the password on Space-Track.org)
2. Notify any collaborators to re-clone — their local copies still have the old history

---

## STEP 4 — Create the GitHub Repository

1. Go to **https://github.com/new**
2. Fill in:
   - **Repository name:** `starlink-over-state-tracker` (or your choice)
   - **Description:** `Real-time Streamlit dashboard tracking SpaceX Starlink satellites over any US state using SGP4 orbital mechanics`
   - **Visibility:** Public (for portfolio) or Private
   - **Do NOT** initialize with README, .gitignore, or license — you already have these
3. Click **Create repository**
4. Copy the repository URL (e.g. `https://github.com/YOUR_USERNAME/starlink-over-state-tracker.git`)

---

## STEP 5 — Initialize Git and Push

Run these commands exactly, in order, from inside the project folder:

```powershell
cd "C:\AI\starlink tracker"

# ── If this is a fresh Git init ──────────────────────────────────
git init
git branch -M main

# ── Stage everything (gitignore protects secrets automatically) ──
git add .

# Sanity-check: confirm no secrets are staged
git status
# Review the list. If anything sensitive appears, run:
#   git restore --staged <filename>
# and add it to .gitignore first.

# ── First commit ─────────────────────────────────────────────────
git commit -m "Initial commit: Starlink Over-State Tracker v1.0

Real-time Streamlit dashboard for tracking SpaceX Starlink satellites
over any US state using SGP4 orbital mechanics, shapely geometry, and
pydeck map visualisation.

Features: 3-colour satellite map, crash recovery, session reports,
dynamic state neighbours, 2-hour auto-stop, credential persistence."

# ── Connect to GitHub ─────────────────────────────────────────────
git remote add origin https://github.com/YOUR_USERNAME/starlink-over-state-tracker.git

# ── Push ─────────────────────────────────────────────────────────
git push -u origin main
```

**If the repo already has commits** (as this one does):
```powershell
cd "C:\AI\starlink tracker"

# Add the remote (only needed once)
git remote add origin https://github.com/YOUR_USERNAME/starlink-over-state-tracker.git

# Push existing history
git push -u origin main
```

---

## STEP 6 — Add Screenshots to the README

The README references images in `docs/screenshots/`. Take these screenshots while the app is running and save them there:

| Filename | What to capture |
|----------|----------------|
| `docs/screenshots/idle_map.png` | Idle screen with a state selected and white satellite dots visible |
| `docs/screenshots/tracking_map.png` | Tracking screen with purple / green / orange dots on satellite imagery |
| `docs/screenshots/satellite_tables.png` | The two live satellite tables below the map |
| `docs/screenshots/previous_sessions.png` | The Previous Sessions panel with 2–3 session cards |

After adding the images:
```powershell
git add docs/screenshots/
git commit -m "Add UI screenshots to README"
git push
```

---

## STEP 7 — Polish the GitHub Repository Page

On GitHub after pushing:

1. **About section** (gear icon top-right of repo):
   - Description: `Real-time Streamlit dashboard tracking SpaceX Starlink satellites using SGP4 orbital mechanics`
   - Website: leave blank or add a Streamlit Cloud deploy URL later
   - Topics: `python` `streamlit` `satellite-tracking` `orbital-mechanics` `sgp4` `skyfield` `pydeck` `space` `spacex` `starlink`

2. **Pin the repository** on your GitHub profile page

3. **Create a Release**:
   ```powershell
   git tag -a v1.0.0 -m "v1.0.0 — initial public release"
   git push origin v1.0.0
   ```
   Then go to GitHub → Releases → Draft a new release → select v1.0.0

---

## STEP 8 — Optional: Deploy to Streamlit Community Cloud (Free)

1. Go to **https://share.streamlit.io**
2. Sign in with GitHub
3. Click **New app** → select your repo → branch `main` → `app.py`
4. Under **Advanced settings → Secrets**, add:
   ```toml
   SPACETRACK_EMAIL = "your_email@example.com"
   SPACETRACK_PASSWORD = "your_password"
   ```
5. Click **Deploy**
6. Add the live URL to your README badge and GitHub About section

---

## Quick Checklist Before Pushing

```
[ ] No real passwords or API keys in any .py / .json / .toml file
[ ] .gitignore covers credentials, cache, session files, venv
[ ] .env.example has placeholder values only
[ ] git ls-files shows nothing sensitive
[ ] README.md has real content (not just template placeholders)
[ ] docs/screenshots/ has at least one real screenshot
[ ] Repository name is clean and professional
[ ] GitHub "About" topics/description filled in
```

---

## File Map: What Gets Committed vs. What Stays Local

| File | Committed to GitHub | Reason |
|------|--------------------|-|
| `app.py` | ✅ Yes | Core application code |
| `requirements.txt` | ✅ Yes | Reproducible installs |
| `README.md` | ✅ Yes | Project documentation |
| `GUIDE.md` | ✅ Yes | User guide |
| `PROMPT.md` | ✅ Yes | AI prompt / design spec |
| `.env.example` | ✅ Yes | Safe template |
| `.gitignore` | ✅ Yes | Protects secrets |
| `docs/` | ✅ Yes | Architecture + screenshots |
| `.env` | ❌ No | Real secrets |
| `.starlink_credentials.json` | ❌ No | Real login |
| `.session_active.json` | ❌ No | Runtime state |
| `.cache_starlink_*.txt` | ❌ No | 3 MB+ TLE data, changes daily |
| `*_session_report_*.md` | ❌ No | Personal data |
| `*_active_session.csv` | ❌ No | Personal data |
| `.venv/` | ❌ No | Gigabytes of dependencies |
