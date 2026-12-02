# Tests de charge (`k6`)

Benchmarks des endpoints Gold (`/analytics/*`), Silver paginés (`/players`, `/transfers`) et `/health`.

## Exécution

```bash
# 1. Démarrer MongoDB + Redis (ou configurer Atlas + Upstash dans backend/.env)
docker compose up -d

# 2. Démarrer l'API en mode production (relever THROTTLE_LIMIT pour éviter les 429 à 100 req/min)
cd backend && THROTTLE_LIMIT=100000 npm run start:prod

# 3. Lancer k6 (cible par défaut : http://localhost:3000/api/v1, season=2024)
k6 run --summary-export=tests/load/summary-redis.json tests/load/k6-analytics.js
```

## Seuils SLA

| Métrique | Cible | Statut (Atlas + Redis) |
| :--- | :---: | :---: |
| Taux d'erreur (`http_req_failed`) | `< 1 %` | ✅ `0,0034 %` |
| `p95` Gold Analytics | `< 350 ms` | ✅ `42,37 ms` |
| `p95` lectures Silver | `< 500 ms` | ✅ `49,14 ms` |
| `p99` global | `< 1200 ms` | ✅ `≤ 675,49 ms` *(max)* |

## Comparatif MongoDB Atlas vs Redis (`2012–2026` complet)

*40 VUs max sur `1m25s` · `864 564` docs Atlas (`802` réf. Bronze · `824 442` Silver · `39 311` Gold) + `4 140 253` lignes Bronze sur Cloudflare R2 (`k6`)*

| Métrique | MongoDB Atlas seul (`REDIS_PORT=6399`) | MongoDB Atlas + Redis (`BACK-05`) | Écart avec Redis |
| :--- | :---: | :---: | :---: |
| **Requêtes totales** | `3 338` | **`29 602`** | **`+786,8 %`** *(8,9×)* |
| **Débit** | `38,82 req/s` | **`346,08 req/s`** | **`+791,5 %`** *(8,9×)* |
| **Latence moyenne** | `523,74 ms` | **`22,57 ms`** | **`-95,7 %`** *(23,2×)* |
| **Latence p50 (médiane)** | `111,75 ms` | **`21,13 ms`** | **`-81,1 %`** |
| **Latence p95 (globale)** | `2 650,57 ms` ❌ | **`41,94 ms`** ✅ | **`-98,4 %`** *(63,2×)* |
| **Latence p95 (Gold Analytics)** | `2 767,18 ms` ❌ | **`42,37 ms`** ✅ | **`-98,5 %`** *(65,3×)* |
| **Latence p95 (lectures Silver)** | `966,61 ms` ❌ | **`49,14 ms`** ✅ | **`-94,9 %`** *(19,7×)* |
| **Latence max** | `4 198,23 ms` | **`675,49 ms`** | **`-83,9 %`** |
| **Taux d'erreur** | `0,0300 %` (`1/3338`)* | **`0,0034 %` (`1/29602`)*** | `0` erreur applicative |

*\*L'unique requête non-200 est la sonde initiale `POST /auth/login` dans `setup()` avant création du compte de test (`checks` : `100 %` sur `59 200` assertions avec Redis).*

## Interprétation

- **Impact critique sur MongoDB Atlas (jeu complet `2012–2026`) :** sans cache, les `40` VUs dépassent les seuils SLA (`p95 = 2,77 s` sur Gold, `966,6 ms` sur Silver) à cause du volume accru (`~5×` plus de docs Gold et `22×` plus d'apparances Silver vs le jeu plafonné initial) et de la latence réseau Atlas M0.
- **Gains de latence (`p95`) avec Redis :** **`-98,5 %`** (`65,3×`) sur Gold (`2,77 s` → `42,37 ms`) et **`-94,9 %`** (`19,7×`) sur Silver (`966,61 ms` → `49,14 ms`), faisant repasser **100 %** des seuils SLA largement au vert.
- **Gain de débit (`+791,5 %`) :** la baisse de latence moyenne (`523,74 ms` → `22,57 ms`) réduit l'itération de `4,49 s` à `482,9 ms` (`sleep(0.3)` inclus), permettant aux mêmes `40` VUs de traiter **`3 700` itérations** au lieu de `417`.
- **Résilience :** lorsque Redis est inaccessible (`REDIS_PORT=6399`), `RedisCacheService` bascule proprement sur MongoDB Atlas sans aucune erreur applicative (`100 %` de checks HTTP `200`).

> **Artefacts :** [`summary-no-redis.json`](summary-no-redis.json) · [`summary-redis.json`](summary-redis.json) *(`setup_data.token` caviardé)*
