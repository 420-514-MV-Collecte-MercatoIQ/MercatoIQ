<div align="center">

# ⚽ MercatoIQ

**European Football Performance & Financial Intelligence Platform ("Moneyball" Analytics)**  
*Connecting on-pitch player output with transfer fees and market valuations across the UEFA Champions League & Top 5 European Leagues (2012–present).*

[![Python](https://img.shields.io/badge/Python-3.11+-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/)
[![Pandas & NumPy](https://img.shields.io/badge/Pandas_%26_NumPy-ETL-150458?style=for-the-badge&logo=pandas&logoColor=white)](https://pandas.pydata.org/)
[![Scikit-Learn](https://img.shields.io/badge/Scikit--Learn-ML_Scouting-F7931E?style=for-the-badge&logo=scikitlearn&logoColor=white)](https://scikit-learn.org/)
[![NestJS](https://img.shields.io/badge/NestJS-10-E0234E?style=for-the-badge&logo=nestjs&logoColor=white)](https://nestjs.com/)
[![MongoDB](https://img.shields.io/badge/MongoDB-7.0-47A248?style=for-the-badge&logo=mongodb&logoColor=white)](https://www.mongodb.com/)
[![Cloudflare R2](https://img.shields.io/badge/Cloudflare_R2-Bronze-F38020?style=for-the-badge&logo=cloudflare&logoColor=white)](https://developers.cloudflare.com/r2/)
[![Redis](https://img.shields.io/badge/Redis-7_Cache-DC382D?style=for-the-badge&logo=redis&logoColor=white)](https://redis.io/)
[![React](https://img.shields.io/badge/React-Vite-61DAFB?style=for-the-badge&logo=react&logoColor=black)](https://vitejs.dev/)

[Architecture](#-medallion--system-architecture) · [Provenance & Schema](#-data-provenance-volume--schema) · [Analytical Questions & ML](#-the-4-analytical-questions-gold-layer--ml) · [Triggers & CLI](#-pipeline-triggers--cli) · [Quick Start](#-quick-start--environments) · [Tests & CI](#-testing-load-benchmarking--ci) · [Team](#-team--git-flow)

</div>

---

## 🧭 Medallion & System Architecture

MercatoIQ ingests **>100,000 unique observations** (`4,140,253` Bronze rows archived in Cloudflare R2 for full `2012–2026` history feeding `864,564` documents in MongoDB Atlas — `802` Bronze reference, `824,442` Silver, `39,311` Gold — or `202,914` distinct Bronze documents in a `--limit 35000` local seed) from [`dcaribou/transfermarkt-datasets`](https://github.com/dcaribou/transfermarkt-datasets) into a three-tier **Medallion Architecture (`Bronze -> Silver -> Gold`)** orchestrated in Python and served by a versioned **NestJS REST API (`/api/v1`)** consumed by a **React (Vite) Web Application**.

```mermaid
flowchart LR
    subgraph Source["Data Sources (CC0 1.0 Batch)"]
        CDN["Transfermarkt R2 CDN<br/>(.csv.gz archives)"]
        Backup["Local Failover<br/>/pipeline/backup_data/"]
    end

    subgraph Medallion["Medallion Architecture (R2 / Local / MongoDB)"]
        Bronze[("🥉 Bronze Layer<br/>r2 / local .csv.gz or 8 bronze_*<br/>(+ reference clubs & competitions)")]
        Silver[("🥈 Silver Layer<br/>Cleaned & Normalized<br/>Embedded vs. Referenced")]
        Gold[("🥇 Gold Layer<br/>4 Analytical Aggregations<br/>+ Scikit-Learn U23 ML")]
    end

    subgraph Serving["API & Client Layer"]
        API["NestJS REST API<br/>/api/v1 + Swagger /api/docs"]
        Redis[("⚡ Redis 7 Cache<br/>Gold, Silver & Portraits")]
        UI["React (Vite) Client<br/>/dashboard, /europe-map & /admin"]
    end

    CDN -->|Primary| Bronze
    Backup -.->|Offline / Auto-Failover| Bronze
    Bronze -->|pandas & NumPy<br/>age_at_match + per_90| Silver
    Silver -->|Aggregations + 5-fold CV ML| Gold
    Gold --> API
    Silver <-->|Paginated CRUD & Clubs| API
    API <-->|Cache-Aside + SCAN/DEL| Redis
    API -->|OPS-01: spawn, @Cron 03:00<br/>& CRUD Gold hook| Bronze
    API <-->|JWT + Google OAuth + RBAC| UI
```

### Architectural & Software Design Patterns
- **Medallion Data Architecture (`Bronze -> Silver -> Gold`):** Separates immutable-keyed raw ingestion, cleaned operational entities, and pre-aggregated analytical read models. Supports three `PIPELINE_BRONZE_STORAGE` modes (`r2` / `local` / `mongo`), storing raw `.csv.gz` archives in S3-compatible **Cloudflare R2** (`boto3`) so full `2012–2026` Silver + Gold (~361 MB) fits cleanly under MongoDB Atlas M0's 512 MB cap while retaining `bronze_competitions` and `bronze_clubs` in MongoDB.
- **Hybrid Document Modeling (`Embedded` vs. `Referenced`):** Tailors MongoDB schemas in `silver_*` to read cardinality and document size bounds.
- **Modular DI, Security & Validation (`Module -> Controller -> Service -> Mongoose Model`):** Enforces separation of concerns in NestJS with `ValidationPipe` (`whitelist`, `forbidNonWhitelisted`, `transform`), declarative `APP_GUARD` security (`ThrottlerGuard` at `100 req/min` global and `10 req/min` on `/auth/*`, `JwtAuthGuard`, `RolesGuard`), `helmet` (with Swagger-specific CSP), `AllExceptionsFilter`, `HttpLoggerMiddleware`, strict CORS, and Google OAuth ID-token sign-in (`POST /auth/google`).
- **Idempotent Batch Upsert & 3-Tier Failover:** Python ETL uses `pymongo` `UpdateOne(..., upsert=True)` (plus fast `insert_many` on empty collections) against unique keys, atomic `.tmp` downloads, and a 3-tier failover chain (`Transfermarkt CDN -> local backup_data/ -> Cloudflare R2`).
- **Redis Cache-Aside & Client Server-State Sync:** NestJS `RedisCacheModule` (`ioredis`) caches Gold analytics, Silver Players/Transfers reads, and Wikipedia player portraits (`GET /players/:id/image`) with non-blocking `SCAN/DEL` invalidation on writes and fail-open fallback to MongoDB. React views pair TanStack Query v5 (`keepPreviousData`) with automatic Gold analytics invalidation on CRUD mutations, RBAC CRUD gating, an Admin Pipeline Console (`/system` & `/admin`), and an opt-in offline `DemoModeContext`.

---

## 📦 Data Provenance, Volume & Schema

### Source, License & Collection Mode
- **Primary Source:** [`dcaribou/transfermarkt-datasets`](https://github.com/dcaribou/transfermarkt-datasets) served as gzipped CSV files from Cloudflare R2 (`TRANSFERMARKT_CDN_BASE`), with automatic failover to `/pipeline/backup_data/` and optional persistence to our own **Cloudflare R2** bucket (`r2_storage.py`).
- **License & Reuse:** **CC0 1.0 Universal (Public Domain)** — open, redistributable, and reusable for analytical and academic processing.
- **Collection Mode & Scope:** **Periodic batch collection** *(not real-time sensor streaming)* filtered to seasons **`2012`–present** across the **Top 5 European Leagues (`GB1`, `ES1`, `IT1`, `L1`, `FR1`) + UEFA Champions League (`CL`)**.
- **Bronze Storage Modes (`PIPELINE_BRONZE_STORAGE`):**
  - `r2`: Uploads raw `.csv.gz` Bronze archives (`4,140,253` rows) to Cloudflare R2 and keeps MongoDB Atlas M0 (< 512 MB cap) for Bronze reference tables (`802` docs) + full `2012–2026` Silver (`824,442` docs) + Gold (`39,311` docs) = **`864,564` Atlas docs**.
  - `local`: Uses `/pipeline/backup_data/` archives directly and writes only Bronze reference tables + Silver + Gold to MongoDB.
  - `mongo`: Persists all 8 `bronze_*` collections in MongoDB (ideal for local Docker MongoDB).
- **Uniqueness Guarantee (>100,000 Observations):** Each Bronze document enforces a MongoDB `unique: true` index on its natural or deterministic source key. Duplicate re-imports update existing records via `upsert=True`, and neither derived Silver/Gold collections nor aggregates are counted toward the 100,000 observation minimum.

### Bronze Collections (202,914 Distinct Verified Source Observations)

| Collection | Local Seed Count* | What 1 Observation Represents | Unique Index Key | Key Fields Retained |
| :--- | :---: | :--- | :--- | :--- |
| `bronze_competitions` | `6` | 1 target European competition | `["competition_id"]` | `competition_id`, `name`, `country_name`, `type` |
| `bronze_clubs` | `796` | 1 football club | `["club_id"]` | `club_id`, `name`, `domestic_competition_id`, `squad_size`, `total_market_value` |
| `bronze_players` | `35,000` | 1 registered player | `["player_id"]` | `player_id`, `name`, `date_of_birth`, `position`, `current_club_id`, `market_value_in_eur` |
| `bronze_games` | `27,112` | 1 official match (`>= 2012`, target competitions) | `["game_id"]` | `game_id`, `competition_id`, `season`, `date`, `home_club_id`, `away_club_id` |
| `bronze_appearances` | `35,000` | 1 player-match performance sheet | `["appearance_id"]` | `appearance_id`, `game_id`, `player_id`, `club_id`, `competition_id`, `minutes_played`, `goals`, `assists`, `yellow_cards`, `red_cards` |
| `bronze_game_events` | `35,000` | 1 in-match event (goal, card, substitution) | `["game_event_id"]` | `game_event_id`, `game_id`, `minute`, `type`, `player_id`, `player_in_id` |
| `bronze_player_valuations` | `35,000` | 1 historical market value snapshot on a date | `["player_id", "date"]` | `player_id`, `date`, `market_value_in_eur`, `current_club_id` |
| `bronze_transfers` | `35,000` | 1 player club-to-club transfer movement | `["transfer_id"]` *(deterministic)* | `transfer_id` (`player_id_date_from_to`), `player_id`, `transfer_date`, `transfer_season`, `from_club_id`, `to_club_id`, `transfer_fee`, `market_value_in_eur` |

*\*Verified with `python3 pipeline/bronze/check_bronze.py` using `--limit 35000` (local dev cap); uncapped full-history ingestion exceeds 1.5M distinct source rows.*

### Silver Layer Design: Embedded vs. Referenced & Indexes

| Pattern | Target Collection(s) | Live Atlas (`2012–2026`)* | Indexes Provisioned | Architectural Justification |
| :--- | :--- | :---: | :--- | :--- |
| **Embedded** | `silver_players` | `16,728` | `player_id` *(unique)*, `(position, current_club.competition_id, current_club.club_id)` | Embeds `current_club` summary (`{ club_id, name, competition_id }`) and up to 10 recent `market_valuations` snapshots directly inside each player document for single-query profile reads with zero joins. |
| **Referenced** | `silver_appearances`<br/>`silver_transfers` | `776,359`<br/>`31,355` | `appearance_id` *(unique)*, `(competition_id, season, player_id, position)`; `transfer_id` *(unique)*, `(to_club_id, season)` | Uses indexed references (`player_id`, `game_id`, `club_id`, `competition_id`, `season`) because active players accumulate 500+ match sheets and clubs execute hundreds of transfers across seasons. |

*\*Live Atlas counts (`472.52 MB / 512 MB` total quota: `353.40 MB` data + `119.12 MB` indexes across `864,567` documents) use Top-5/UCL scoping with Bronze `.csv.gz` archives (`4,140,253` raw rows) stored in Cloudflare R2. Local Docker dev runs with `--bronze-storage mongo --limit 35000` store `202,914` Bronze docs + `35,000` docs per Silver collection directly in MongoDB.*

### EDA & Bronze -> Silver -> Gold Processing
1. **Sanitization & Schema Validation (`bronze_ingest.py`):** Verifies required CSV columns early, converts `NaN`/empty strings to Mongo `null`, stamps `_ingested_at` / `_source`, and enforces `MIN_SEASON=2012` + `TARGET_COMPETITIONS`.
2. **Vectorized Normalization (`silver_transform.py`):** Uses `pandas` and `NumPy` to compute `age_at_match` from `date_of_birth`, vectorized per-90 rates `(stat / minutes_played) * 90` guarded against zero minutes, parsed integer `season` keys (`24/25 -> 2024`), and embedded club/valuation summaries.
3. **Analytical Aggregations & ML (`gold_layer.py`):** Materializes pre-joined, sorted documents into the 4 Gold collections so the NestJS API serves paginated/filtered responses without client-side aggregation.

---

## 🎯 The 4 Analytical Questions (Gold Layer & ML)

| # | Analytical Question | Gold Collection | Live Atlas (`2012–2026`) | Key Metrics Exposed | Status |
| :---: | :--- | :--- | :---: | :--- | :---: |
| **Q1** | **Club Financial Transfer ROI:** *Which clubs achieve the highest value gain & offensive output per EUR spent on transfers?* | `gold_club_transfer_roi` | `6,475` | `total_fees_paid_eur`, `total_value_gain_eur`, `roi`, `ga_per_m_eur` | ✅ **Live** |
| **Q2** | **U23 Talent Scouting + ML (+5pt Bonus):** *Which U23 players outperform their market value based on `per_90` output and our ML model?* | `gold_undervalued_scouting` | `7,815` | `market_value_eur`, `estimated_value_eur`, `undervalue_ratio` | ✅ **Live** |
| **Q3** | **Big-Match Pressure (UCL vs. Domestic):** *Which players step up or drop off in the UEFA Champions League (`CL`) vs. Top 5 domestic leagues?* | `gold_ucl_vs_domestic` | `5,988` | `ucl_goals_per_90`, `domestic_goals_per_90`, `goals_per_90_delta` | ✅ **Live** |
| **Q4** | **Late-Game Super-Subs:** *Which substitutes generate the highest decisive goal contribution rate off the bench?* | `gold_super_subs` | `19,033` | `sub_appearances`, `sub_goal_contributions_per_90`, `super_sub_score` | ✅ **Live** |

### Detailed Methodology for Two Core Analyses

#### 1. Q1 — Club Financial Transfer ROI (`gold_club_transfer_roi`)
- **Data Used:** `silver_transfers` (`to_club_id`, `season`, `transfer_fee_eur`, `market_value_at_transfer_eur`), `silver_appearances` (`goals`, `assists` grouped by `club_id`, `season`), and `bronze_clubs` (`name`, `domestic_competition_id`).
- **Method (`pandas` / `NumPy`):** Computes per-transfer `value_gain_eur = market_value_eur - fee_eur`, aggregates spending and valuation gains by `(club_id, season)`, joins club-season offensive contributions (`total_ga = total_goals + total_assists`), and computes `roi = total_value_gain_eur / total_fees_paid_eur` and `ga_per_m_eur = total_ga / (total_fees_paid_eur / 1e6)` whenever `total_fees_paid_eur > 0` (`null` on free/zero-spend windows to avoid division-by-zero distortion).
- **Expected Result & Decision Support:** Highlights clubs generating positive market-value appreciation and goal contributions per million EUR invested, enabling sporting directors to benchmark recruitment efficiency across leagues and seasons.

#### 2. Q2 — U23 Undervalued Scouting via Machine Learning (`gold_undervalued_scouting` — ML Bonus)
- **Data Used:** `silver_appearances` grouped by `(player_id, season)`, enriched with `silver_players` (`current_market_value_eur`, `date_of_birth`, `position`) and `bronze_clubs`. Filtered to **`age <= 23`**, **`minutes_played >= 450`** *(minimum 5 full-match equivalents)*, and strictly positive market value.
- **Method (`scikit-learn` + `NumPy`):** Builds a `ColumnTransformer` applying `StandardScaler` to 9 numeric features (`age`, `minutes_played`, `appearances`, `goals_per_90`, `assists_per_90`, `ga_per_90`, `yellow_cards`, `red_cards`, `season`) and `OneHotEncoder(handle_unknown="ignore")` to `position` and `competition_id`. Evaluates `Ridge` vs. `RandomForestRegressor` against log-transformed valuations `log1p(market_value_eur)` using **5-fold shuffled `KFold` cross-validation (`cross_val_predict`)** to avoid in-sample overfitting. The higher out-of-fold `R²` estimator produces `estimated_value_eur = expm1(y_pred)` and `undervalue_ratio = estimated_value_eur / market_value_eur`.
- **Observed Validation & Output (`pipeline/run_pipeline.py --layer gold`):** On the full `2012–2026` dataset (`7,815` U23 player-season records), 5-fold CV selected **`Ridge`** with **`R² = 0.5704`** *(log space)* and **`MAE = 8,325,335.99 EUR`** *(on small `--limit 35000` dev seeds, `RandomForestRegressor` can win depending on sample size)*. These predictions flow directly into `GET /api/v1/analytics/scouting-u23` and the `/scouting` scatter chart so scouts can inspect undervalued candidates before market repricing.

### Parameters, Insufficient Data, Biases & Limitations
- **Thresholds:** `PIPELINE_MIN_SEASON=2012`; Q2 requires `max_age <= 23` and `minutes_played >= 450`; Q4 requires `min_sub_apps >= 3`, `min_sub_minutes >= 60`, identifies late impact at `sub_on_minute >= 70`, and falls back to `minutes_played <= 40` when `bronze_game_events` rows are unavailable. Records below these thresholds or missing required keys are excluded rather than zero-imputed.
- **Biases & Limits:**
  1. Transfermarkt market values represent crowd/editorial estimates rather than audited contract values and exclude wages, agent fees, and conditional add-ons.
  2. Premier League (`GB1`) financial inflation and league-level TV revenue introduce league fixed-effects not explained solely by goals/assists (explaining the `R² = 0.5704` ceiling when predicting valuation from match stats alone).
  3. Goal/assist per-90 metrics favor attackers over defenders/goalkeepers despite `position` one-hot encoding, so `undervalue_ratio` should be filtered by `position` during scouting.
  4. Transfer market inflation between `2012` and `2026` shifts nominal EUR baselines over time, requiring `season` filtering when comparing clubs or players.

---

## ⏱️ Pipeline Triggers & CLI

Every run of [`pipeline/run_pipeline.py`](pipeline/run_pipeline.py) records a structured execution document in MongoDB collection `pipeline_logs` (`run_id`, `trigger_type`, `layer`, `status`, `started_at`, `duration_ms`, `records_processed`, `details`, `error_message`). A real execution export is stored in [`docs/logs/sample_pipeline_log.json`](docs/logs/sample_pipeline_log.json) *(run `a97fd1ec-14f2-479e-8835-837d899c65b9`: `7,149 ms`, `8,232` Gold records written)*.

- **CLI / Manual Modes *(Live)*:** Supports `--trigger manual|cron|crud`, `--layer all|bronze|silver|gold`, `--bronze-storage r2|local|mongo`, `--reset` (drops selected layer collections before rebuilding), `--offline`, and `--limit N` for fast reproducible tests.
- **Automatic Periodic `@Cron` Scheduling *(Live — `OPS-01`)*:** `PipelineService` (`backend/src/pipeline/pipeline.service.ts`) runs `@Cron(CronExpression.EVERY_DAY_AT_3AM)` (`0 3 * * *` daily at `03:00`) via `child_process.spawn` (`--trigger cron --layer all`), governed by `PIPELINE_CRON_ENABLED` (`true` by default), `PIPELINE_TIMEOUT_MS` (`600000` ms), and a single-flight concurrency lock.
- **Event-Driven Post-CRUD Gold Refresh *(Live — `OPS-01`)*:** Creating, updating, or deleting a Player or Transfer invokes `triggerCrudGoldRefresh()` asynchronously (`--trigger crud --layer gold`) and purges Redis `analytics:*` keys upon completion so dashboards reflect changes automatically.
- **Admin Manual Trigger & Metrics *(Live — `OPS-01`)*:** `POST /api/v1/admin/pipeline/trigger` (`@Roles('admin')`, layer `all | bronze | silver | gold`, returns `202 Accepted` or `409 Conflict` if a run is already active) and `GET /api/v1/admin/metrics` (Medallion document counts, recent `pipeline_logs`, success rate & Redis cache stats).

```bash
# Quick dev seed in local Mongo (cap at 35,000 rows per dataset -> >200k distinct Bronze docs)
.venv/bin/python pipeline/run_pipeline.py --trigger manual --layer bronze --bronze-storage mongo --limit 35000

# Full 2012–2026 run with Bronze in Cloudflare R2 & clean Silver/Gold rebuild in Atlas
.venv/bin/python pipeline/run_pipeline.py --trigger manual --layer all --bronze-storage r2 --reset

# Force offline failover mode (read strictly from /pipeline/backup_data/)
.venv/bin/python pipeline/run_pipeline.py --trigger manual --layer bronze --offline

# Run Bronze -> Silver cleaning and normalization
.venv/bin/python pipeline/run_pipeline.py --trigger manual --layer silver

# Run all 4 Gold aggregations + U23 Scikit-Learn CV model (Q1-Q4)
.venv/bin/python pipeline/run_pipeline.py --trigger manual --layer gold

# Verify Bronze document counts, unique indexes & >100,000 observation requirement
.venv/bin/python pipeline/bronze/check_bronze.py
```

---

## 🚀 Quick Start & Environments

### 1. Clone with Submodules & Configure Environment
```bash
git submodule update --init --recursive
cp .env.example .env
cp backend/.env.example backend/.env
cp frontend/.env.example frontend/.env
```
- **Environments:** Configure `development` via Docker Compose (`localhost:27017` / `:6379`) and watch servers; CI/local `test` via mocked unit/Spec suites + Newman/k6; and `production` via compiled bundles (`backend/dist` + `frontend/dist`), strong `JWT_SECRET`, restricted `CORS_ORIGIN`, and managed MongoDB Atlas / Redis Cloud URIs *(cloud provisioning tracked in `DEPLOY-01`–`03`)*.

### 2. Start MongoDB 7 & Redis 7
```bash
docker compose up -d
```
- **`mercatoiq-mongodb`** (`localhost:27017`) automatically runs [`scripts/mongo-init.js`](scripts/mongo-init.js) to provision collections and unique/compound indexes.
- **`mercatoiq-redis`** (`localhost:6379`) powers `RedisCacheModule` (`ioredis`, supporting `REDIS_URL` or `REDIS_HOST`/`REDIS_PORT`, `REDIS_TTL_SECONDS=300`) with Cache-Aside on Gold analytics, Silver CRUD reads, and Wikipedia portraits, plus automatic `SCAN/DEL` invalidation and fail-open fallback to MongoDB.

### 3. Run the Python Data Pipeline (`/pipeline`)
```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r pipeline/requirements.txt

.venv/bin/python pipeline/run_pipeline.py --trigger manual --layer all
```

### 4. Start the NestJS Backend (`/backend`)
```bash
cd backend
npm install
npm run start:dev     # Development watch mode on http://localhost:3000
# Production build & launch:
# npm run build && npm run start:prod
```
- **Healthcheck:** [`http://localhost:3000/api/v1/health`](http://localhost:3000/api/v1/health) (`@Public()`)
- **Swagger UI:** [`http://localhost:3000/api/docs`](http://localhost:3000/api/docs) *(versioned OpenAPI 3 schemas + persistent JWT Bearer Authorize; see [backend/README.md](backend/README.md))*
- **Live API Route Groups (`/api/v1`):**
  - `Auth` (`@Public()`, throttled `10 req/min`): `POST /auth/register`, `POST /auth/login`, `POST /auth/google` (Google ID token verification)
  - `Players` (JWT + Redis cache): `GET /players`, `GET /players/:id`, `GET /players/:id/image` *(Wikipedia REST API v1 + MediaWiki fallback)*, `POST /players`, `PATCH /players/:id`, `DELETE /players/:id`
  - `Transfers` (JWT + Redis cache): `GET /transfers`, `GET /transfers/:id`, `POST /transfers`, `PATCH /transfers/:id`, `DELETE /transfers/:id`
  - `Clubs & Competitions` (JWT): `GET /competitions`, `GET /clubs`, `GET /clubs/:id`
  - `Analytics (Gold)` (JWT + Redis Cache-Aside): `GET /analytics/kpis`, `/club-roi`, `/scouting-u23`, `/ucl-vs-domestic`, `/super-subs`
  - `Admin & Pipeline` (`@Roles('admin')`, `403` for `user`): `POST /admin/pipeline/trigger` (`202` / `409`), `GET /admin/metrics`
- **Python Virtualenv Bridge:** When using the monorepo `.venv`, set `PYTHON_BIN=../.venv/bin/python3` in `backend/.env` so `PipelineService` spawns the Python runtime containing `pandas`, `NumPy`, `scikit-learn`, `pymongo`, and `boto3`.
- **Postman Collection:** [`backend/docs/postman/MercatoIQ.postman_collection.json`](backend/docs/postman/MercatoIQ.postman_collection.json) & [`MercatoIQ.postman_environment.json`](backend/docs/postman/MercatoIQ.postman_environment.json) (`npm run test:postman` in `backend/`)

### 5. Start the React Web Client (`/frontend`)
```bash
cd frontend
npm install
npm run dev           # Development server on http://localhost:5173
# Production build:
# npm run build
```

---

## 🧪 Testing, Load Benchmarking & CI

| Layer | Runner & Scope | Latest Verified Result |
| :--- | :--- | :--- |
| **Python Pipeline** | `.venv/bin/python -m unittest discover -s pipeline -p "test_*.py" -v` (`test_bronze.py`, `test_silver.py`, `test_gold.py`) | **22/22 tests passing** (Bronze CDN/local/R2 failover, `--reset`, storage modes, Silver math/embeddings, Gold Q1–Q4 + ML CV) |
| **NestJS Backend** | `cd backend && npm run test:cov && npm run test:e2e` (Jest unit + OpenAPI + Supertest E2E); `npm run test:postman` (Newman) | **27/27 unit suites (`134/134` tests) + 3/3 Supertest E2E suites (`18/18` tests) passing** (`87.7%` stmts, `88.17%` lines, `78.69%` funcs, `73.8%` branches — well above the enforced `>= 70%` threshold; covers CRUD, Gold analytics, Redis `SCAN/DEL` invalidation, JWT/RBAC `401`/`403`/`400` & `ThrottlerGuard` `429`) |
| **React Frontend** | `cd frontend && npm run typecheck && npm run build && npx vitest run` | **28/28 suites / 90/90 tests passing** |
| **Load Testing (`k6`)** | [`tests/load/k6-analytics.js`](tests/load/k6-analytics.js) on full `2012–2026` Atlas + R2 dataset (`40` VUs, `1m25s`) | **Completed** — Redis cuts Gold `p95` by **`-98.5%`** (`2,767 ms -> 42.37 ms`) and Silver `p95` by **`-94.9%`** (`966.6 ms -> 49.14 ms`), boosting throughput **`+791.5%`** (`38.8 -> 346.1 req/s`) with `0` app errors ([`tests/load/README.md`](tests/load/README.md)) |
| **GitHub Actions CI** | [`.github/workflows/ci.yml`](.github/workflows/ci.yml) on push/PR to `develop` and `main` | Runs `pipeline-tests`, `frontend-checks`, and `backend-checks` automatically |

---

## 📂 Monorepo Structure

```text
MercatoIQ/
├── .github/workflows/ci.yml         # CI workflow (Python pipeline, Frontend build/Vitest, Backend build/Jest)
├── backend/                         # [Submodule] NestJS 10 REST API (/api/v1, JWT/Google OAuth/RBAC, Redis, Helmet/Throttler, Mongoose, Swagger)
├── frontend/                        # [Submodule] React (Vite) Web Client (/dashboard, /europe-map, FUT cards, Copilot & /admin)
├── docs/logs/
│   └── sample_pipeline_log.json     # Exported sample MongoDB pipeline_logs run artifact
├── pipeline/                        # Python 3 Medallion ETL & Machine Learning Pipeline
│   ├── backup_data/                 # Local .csv.gz / .csv failover directory
│   ├── config.py                    # Env config, Mongo/R2 settings, CDN URLs & Bronze/Silver/Gold registry
│   ├── run_pipeline.py              # CLI entrypoint (--layer, --bronze-storage, --reset) with pipeline_logs audit
│   ├── bronze/                      # Bronze layer: raw ingestion, failover & R2 storage
│   │   ├── downloader.py            # Atomic R2 CDN downloader with local & R2 failover
│   │   ├── r2_storage.py            # Cloudflare R2 S3-compatible upload/download helpers (boto3)
│   │   ├── bronze_ingest.py         # Chunked idempotent Bronze ingestion (r2 / local / mongo) & unique indexes
│   │   └── check_bronze.py          # Verification CLI for unique indexes & >100k observation target
│   ├── silver/                      # Silver layer: cleaning & hybrid document modeling
│   │   └── silver_transform.py      # Pandas/NumPy cleaning, age_at_match, per_90 & Embedded/Referenced builders
│   ├── gold/                        # Gold layer: Q1-Q4 analytical aggregations & ML scouting
│   │   ├── gold_common.py           # Gold index creation & idempotent batch upserts
│   │   ├── gold_club_roi.py         # Q1 aggregation: club transfer ROI & G+A per EUR spent
│   │   ├── gold_scouting_u23.py     # Q2 ML pipeline: U23 features & 5-fold CV fair-value estimator
│   │   ├── gold_ucl_vs_domestic.py  # Q3 aggregation: UCL vs Top-5 domestic per-90 comparison
│   │   ├── gold_super_subs.py       # Q4 aggregation: substitute >70th min impact & super_sub_score
│   │   └── gold_layer.py            # Gold layer orchestrator (Q1-Q4)
│   └── tests/                       # Pipeline unit test suite
│       ├── test_bronze.py           # Failover, R2 storage, NaN cleaning & deterministic transfer_id tests
│       ├── test_silver.py           # Embedded players, per_90 NumPy math & season parsing tests
│       └── test_gold.py             # Gold Q1-Q4 calculations & U23 ML estimation tests
├── scripts/
│   └── mongo-init.js                # Docker startup script creating Bronze/Silver/Gold collections & indexes
├── tests/load/
│   ├── k6-analytics.js              # Authenticated k6 load test targeting Gold & Silver endpoints
│   ├── summary-no-redis.json        # Redacted k6 baseline report on MongoDB Atlas (2012–2026 dataset)
│   ├── summary-redis.json           # Redacted k6 report with Redis Cache-Aside enabled
│   └── README.md                    # k6 execution guide & Atlas vs Redis benchmark report
├── docker-compose.yml               # Local MongoDB 7.0 + Redis 7-alpine services
└── .env.example                     # Root environment variables template
```

---

## 🤝 Client Origin & Reuse

- **Frontend Client Origin (`frontend/`):** Built specifically for MercatoIQ using React 19, TypeScript, Vite 6, Tailwind CSS v4, TanStack Query v5, Recharts, i18next, and Lucide under MIT/ISC open-source licenses. AI assistance was used for initial UI component scaffolding and layout iteration, while full-stack `/api/v1` wiring, JWT/RBAC route guards, validation matching NestJS DTOs, parallel Top-5 league analytical views, and defensive error handling were adapted, tested, and integrated by the team (see [`frontend/README.md`](frontend/README.md)).
- **Data Reuse:** `dcaribou/transfermarkt-datasets` is reused under **CC0 1.0**.
- **Academic Integrity:** Individual `IAGraphie` declarations are submitted separately outside this public repository.

---

## 👥 Team & Git Flow

Tracked on our public **[GitHub Project Board — MercatoIQ (420-514)](https://github.com/users/Haroune07/projects/3)**:

| Member | Primary Ownership | Current Status |
| :--- | :--- | :--- |
| **`@Haroune07`** | Monorepo Infra, Docker, Python Pipeline (Bronze / Silver / Gold / ML / R2) & QA | ✅ `INFRA-01`, `BACK-01`, `PIPE-01`–`05` (`#58`, `#60`, `#62` R2 Bronze), `TEST-03` (`k6` benchmarks), Google OAuth & `#49` Done · 🔄 `QA-02` (`#47`) |
| **`@amineelghazi`** | Mongoose Schemas (Silver/Gold), Paginated CRUD, Gold API, Portraits, Redis Cache & E2E | ✅ `BACK-02`–`05` (incl. Redis Cache), `BACK-07` (`#50` Wikipedia portraits), `DOCS-01` (Swagger), `TEST-01` (`#20` Supertest E2E) Merged · 🔄 `DEPLOY-03` (`#25`) |
| **`@ddryad`** | Auth JWT/RBAC (`user`/`admin`), API Security, Pipeline Spawn (`OPS-01`) & Security E2E | ✅ `SEC-01`, `SEC-02`, `OPS-01` (`#40`–`#42` spawn, `@Cron`, admin trigger & metrics), `TEST-02` (`#21` security E2E & 70% coverage gate) Merged · 🔄 `DEPLOY-02` (`#24`) |
| **`@Sirmator`** | React UI Views, Admin Monitoring Console + Clubs/Competitions & Backend Guard/Filter Tests | ✅ `FRONT-01`–`04` (`#15`, `#34`, `#36`, `#37`, `#38`, `#48`), `BACK-06` (`/clubs` & `/competitions`), `TEST-04` (`#64`), `TEST-05` (`#65`) Merged |

### Branching Convention
- **`main`** — Stable production & milestone releases.
- **`develop`** — Active integration branch.
- **`feature/<ticket>-<short-name>`** — Per-issue feature branches *(e.g., `feature/pipe-01-bronze`, `feature/pipe-03c-q2-q4-gold`, `feature/SEC-01`)*.
