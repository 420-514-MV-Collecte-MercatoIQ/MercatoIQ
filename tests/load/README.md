# MercatoIQ Load Testing (`k6`)

Benchmarks Gold analytics endpoints (`/analytics/kpis`, `/analytics/club-roi`, `/analytics/scouting-u23`, `/analytics/ucl-vs-domestic`, `/analytics/super-subs`), Silver paginated reads (`/players`, `/transfers`), and `/health`.

## Prerequisites

1. **Docker services running** (MongoDB 7 + Redis 7):
   ```bash
   docker compose up -d
   ```
2. **Gold & Silver collections populated** via the Python pipeline (`pipeline/run_pipeline.py`).
3. **NestJS backend running** on `http://localhost:3000` *(raise `THROTTLE_LIMIT` during load testing so `@nestjs/throttler` does not cap at 100 req/min)*:
   ```bash
   cd backend && THROTTLE_LIMIT=100000 npm run start:prod
   ```
4. **Install `k6`**: <https://grafana.com/docs/k6/latest/set-up/install-k6/>

## Run Load Tests

```bash
# Default target: http://localhost:3000/api/v1, season=2024
k6 run tests/load/k6-analytics.js

# Custom API base URL or season
BASE_URL=http://localhost:3000/api/v1 SEASON=2023 k6 run tests/load/k6-analytics.js

# Save JSON summary for before/after Redis cache comparison
k6 run --summary-export=tests/load/summary-redis.json tests/load/k6-analytics.js
```

## Target SLA Thresholds

| Metric | Target |
| :--- | :--- |
| Error rate (`http_req_failed`) | `< 1%` |
| Gold analytics `p95` latency | `< 350 ms` |
| Silver paginated `p95` latency | `< 500 ms` |
| Overall `p99` latency | `< 1200 ms` |

## Redis Cache Comparison Log

Benchmarked locally on **Dec 1, 2026** (`k6 v0.55.0`, 40 max VUs over `1m25s`: `20s` ramp-up → `45s` @ 40 VUs → `20s` ramp-down, `THROTTLE_LIMIT=100000`, `202,914` Bronze docs / `35,000` Silver docs per collection / `8,232` Gold docs across Q1–Q4):

| Scenario | Total Requests | Throughput (req/s) | Avg Latency | p50 Latency | p95 Latency | Max Latency | Error Rate |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **MongoDB only** (`REDIS_PORT=6399`, cache fallback) | `24,506` | `287.72 req/s` | `35.03 ms` | `22.88 ms` | `108.52 ms` | `334.64 ms` | `0.0041%` (`1/24506`)* |
| **MongoDB + Redis 7** (`BACK-05` enabled) | `38,762` | **`454.25 req/s`** | **`8.12 ms`** | **`6.70 ms`** | **`20.82 ms`** | **`83.62 ms`** | **`0.0026%`** (`1/38762`)* |

*\*The single non-200 request in each run is the initial `setup()` `POST /auth/login` probe before registering the disposable k6 test user (`checks`: `100.00%` passing across all `77,520` Redis-enabled assertions).*

### Endpoint-Group `p95` Breakdown & Interpretation
- **Gold Analytics (`GET /analytics/*`):** `132.35 ms` (`MongoDB only`) → **`20.82 ms`** (`Redis 7`) — **6.4x faster `p95`**.
- **Silver Paginated Reads (`GET /players`, `GET /transfers`):** `95.62 ms` (`MongoDB only`) → **`13.63 ms`** (`Redis 7`) — **7.0x faster `p95`**.
- **Throughput:** `+57.9%` (`287.72` → `454.25 req/s`) with **100% of SLA thresholds met** (`p95 < 350 ms` analytics, `p95 < 500 ms` silver, `http_req_failed < 1%`; default `k6 --summary-export` reports `p90`, `p95`, and `max`, so `p99 <= max`: `334.64 ms` without Redis / `83.62 ms` with Redis vs. `1200 ms` SLA).
- **Artifacts:** [`tests/load/summary-no-redis.json`](summary-no-redis.json) and [`tests/load/summary-redis.json`](summary-redis.json) (`setup_data.token` redacted).
