# qo-job

**English** | [Bahasa Indonesia](README.id.md)

An automated IT job aggregator, local web dashboard, and AI-powered WhatsApp group bot built with **Python stdlib**, **SQLite**, and **Node.js (Baileys)** — zero external Python dependencies, localhost-only dashboard (`127.0.0.1:8765`), and multi-language UI (**English** default + **Bahasa Indonesia** toggle).

---

## Architecture

```mermaid
flowchart LR
    S["17+ Job Sources & Official ATS APIs"] --> P["loker.py (Pull, Verify, Score)"]
    P --> DB[("loker.db (SQLite WAL)")]
    DB --> W["panel.py + web/index.html (Local Dashboard)"]
    W --> Q["out/queue.json (Rolling Queue)"]
    W --> OB["wabot/outbox/ (Zero-Downtime Queue)"]
    OB --> L["wabot/listen.mjs (Single WA Session)"]
    L <--> WA["WhatsApp Groups"]
    L <--> AI["Gemini AI (Intent & Persona)"]
    L <--> DB
```

---

## Key Features

- **Unified AI + ATS Resume Dashboard:** Upload a resume (`.pdf`, `.docx`, `.txt`) or paste text to get an instant deterministic ATS check followed automatically by **Gemini AI structured CV evaluation** (0–100 score across 4 pillars, seniority level, strengths, priority fixes, and rewritten ATS summary). The database matcher then **adapts `loker.db` job rankings directly to the AI-extracted skills, target titles, seniority level, and exclude filters**, alongside **Skill Gap Analysis**, **ATS Raw Parse Preview**, and 7-day market analytics.
- **Multi-Source Job Aggregation (17+ Sources):** Pulls IT jobs from official ATS boards (`Greenhouse`, `Ashby`, `Lever`), Indonesian & SEA portals (`JobStreet`, `LinkedIn`, `Indeed`, `Kalibrr`, `Cake`, `JobStreet SG/MY`, `LinkedIn Asia`, `Kalibrr SEA`), and global remote boards (`Himalayas`, `WeWorkRemotely`, `Jobicy`, `RemoteOK`, `Remotive`, `Working Nomads`, `Hacker News`, `Python Jobs`, `Y Combinator`, `Arbeitnow`), plus browser-saved HTML import via `incoming/`.
- **Official Career Page as Source of Truth:** Automatically verifies listings against official ATS JSON APIs (`boards-api.greenhouse.io`, `api.lever.co`, `api.ashbyhq.com`) and LinkedIn job detail pages — overwriting inaccurate aggregator locations/remote claims, removing closed (`404`) jobs, and running quietly in the background while idle.
- **Strict Quality & Eligibility Scoring:** Filters out scams, agencies/outsourcing penalties, non-IT noise, non-English/ID foreign titles, and region-locked remote listings unless Indonesia/APAC/Worldwide or Visa Sponsorship/Relocation is explicitly supported.
- **Rolling Conveyor-Belt Queue & Separate Schedules:**
  - **DB Update Schedule** (`pullSchedule`): pulls new jobs into SQLite without touching your send queue or interrupting the WhatsApp bot.
  - **Send Queue Schedule** (`schedule`): sends from `out/queue.json` using flexible minute-precision intervals (e.g. every 30m, 45m, 1h, 3h). Each sent job is automatically removed and topped up from the database.
- **Zero-Downtime WhatsApp Group Bot (`@loker` / Reply-to-Bot):**
  - Uses a single Baileys session (`wabot/listen.mjs`) for both live chat replies and scheduled broadcasts via `wabot/outbox/`.
  - Gemini AI parses natural-language job requests (with 15-minute per-sender follow-up context, per-group FIFO reply queue, and customizable reply personas).
  - Sandbox **Test Group** (`testJids`) support so you can test broadcasts without marking jobs as sent for production groups.
- **Multi-Language Dashboard (`EN` | `ID`):** Defaults to **English** with an instant topbar toggle to **Bahasa Indonesia**.

---

## Quick Start

### Prerequisites
- **Python 3.9+** (standard library only — no `pip install` required)
- **Node.js 18+** (for the Baileys WhatsApp client in `wabot/`)
- Optional: **Google Gemini API key** for conversational group bot features

### 1. Clone & Configure

```bash
git clone https://github.com/tissetyo/qo-job.git
cd qo-job
cp config.example.json config.json
```

Install WhatsApp bot dependencies:

```bash
cd wabot && npm install && cd ..
```

### 2. Start the Local Dashboard

```bash
sh panel.sh start
```

Open **http://127.0.0.1:8765** in your browser (or double-click `buka-panel.command` on macOS).

Useful lifecycle commands:

| Action | Command |
|---|---|
| Start panel | `sh panel.sh start` |
| Stop panel + bot | `sh panel.sh stop` |
| Restart after edits | `sh panel.sh restart` |
| Check running status | `sh panel.sh status` |
| Open dashboard URL | `sh panel.sh open` |

### 3. Pair WhatsApp & Select Groups

1. Open the dashboard (`http://127.0.0.1:8765`) and click **Pair WA** to scan the QR code from **WhatsApp → Linked Devices**.
2. Go to **Schedule & Groups → Detect** to list your WhatsApp groups.
3. Mark production target group(s) as **Main** (`allowedJids`) and optional sandbox group(s) as **Test** (`testJids`).
4. *(Optional)* Go to **Group Bot → Gemini AI**, paste your Gemini API key, pick a reply style, and enable **Bot @loker**.

---

## Supported Job Sources

| Category | Sources | Notes |
|---|---|---|
| **Official ATS** | `company` (Greenhouse, Ashby, Lever) | Highest accuracy; add slugs in **Settings → Official Company ATS** (`ashby:supabase`, `greenhouse:xendit`, etc.) |
| **Indonesia & Asia** | `jobstreet`, `linkedin`, `indeed`, `kalibrr`, `cake`, `jobstreet_sea`, `linkedin_sea`, `kalibrr_sea` | LinkedIn reads full job detail pages for accurate `Remote`/`Hybrid`/`Onsite` & closed-job detection |
| **Startups & Tech** | `hn` (Hacker News *Who is Hiring*), `ycombinator`, `pythonjobs` | Public APIs / RSS |
| **Global Remote** | `himalayas`, `wwr`, `jobicy`, `remoteok`, `remotive`, `workingnomads`, `arbeitnow` | Verified against official ATS APIs to catch false "Worldwide" tags |
| **Browser HTML Import** | `glints`, `glassdoor`, `wellfound`, `nodeflair`, `techinasia` | Save search results page (`Cmd+S → Webpage, HTML Only`) to `incoming/<platform>.html` and click **Pull New Jobs** |

---

## CLI Reference (`loker.py`)

```bash
# Pull latest jobs from all enabled sources
python3 loker.py pull

# Re-score and clean the database with current quality rules
python3 loker.py rejudge

# Verify unverified listings against official ATS APIs / LinkedIn detail pages
python3 loker.py verify --limit 15

# Build the send queue from SQLite (instant, DB-only)
python3 loker.py queue --limit 10

# Test the group bot query engine without sending to WhatsApp
python3 loker.py ask --json --dry -- "@loker backend golang remote"

# Show database statistics
python3 loker.py stats
```

---

## 24/7 Deployment (GCP Free Tier)

You can deploy `qo-job` on a Google Cloud `e2-micro` VM:

```bash
export LOKER_GCP_PROJECT="your-gcp-project-id"
sh deploy-gcp.sh                # create VM, install dependencies, start systemd service
sh deploy-gcp.sh --update-only  # upload code updates & restart service
```

Access the remote dashboard securely over an SSH tunnel:

```bash
export LOKER_GCP_PROJECT="your-gcp-project-id"
sh buka-panel-gcp.command
```

---

## Security & Privacy

- The web dashboard binds **exclusively to `127.0.0.1`** and validates `Host` headers to prevent DNS rebinding.
- Sensitive local files are excluded via `.gitignore` and **must never be committed**:
  - `ai.key` (Gemini API key)
  - `wabot/auth/` (active WhatsApp session credentials)
  - `config.json` (your group JIDs & allowed sender IDs)
  - `loker.db*`, `panel.state.json`, `wabot/log/`, `wabot/outbox/`
- Group bot prompts enforce strict JSON-only intent parsing with bounded reply lengths, resisting prompt-injection attempts by design.

---

## License

MIT
