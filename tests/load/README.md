# Tests de charge (`k6`)

Benchmarks des endpoints Gold (`/analytics/*`), Silver paginés (`/players`, `/transfers`) et `/health`.

## Exécution

```bash
# 1. Démarrer MongoDB + Redis (racine du monorepo)
docker compose up -d

# 2. Démarrer l'API en mode production (relever THROTTLE_LIMIT pour éviter les 429 à 100 req/min)
cd backend && THROTTLE_LIMIT=100000 npm run start:prod

# 3. Lancer k6 (cible par défaut : http://localhost:3000/api/v1, season=2024)
k6 run --summary-export=tests/load/summary-redis.json tests/load/k6-analytics.js
```

## Seuils SLA

| Métrique | Cible | Statut (avec Redis) |
| :--- | :---: | :---: |
| Taux d'erreur (`http_req_failed`) | `< 1 %` | ✅ `0,0026 %` |
| `p95` Gold Analytics | `< 350 ms` | ✅ `20,82 ms` |
| `p95` lectures Silver | `< 500 ms` | ✅ `13,63 ms` |
| `p99` global | `< 1200 ms` | ✅ `≤ 83,62 ms` *(max)* |

## Comparatif MongoDB vs Redis 7

*40 VUs max sur `1m25s` · `202 914` docs Bronze · `35 000` docs Silver/collection · `8 232` docs Gold (`k6 v0.55.0`)*

| Scénario | Requêtes | Débit | p50 | p95 | Max | Erreurs |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: |
| **MongoDB seul** (`REDIS_PORT=6399`) | `24 506` | `287,72 req/s` | `22,88 ms` | `108,52 ms` | `334,64 ms` | `0,0041 %` (`1/24506`)* |
| **MongoDB + Redis 7** (`BACK-05`) | **`38 762`** | **`454,25 req/s`** | **`6,70 ms`** | **`20,82 ms`** | **`83,62 ms`** | **`0,0026 %`** (`1/38762`)* |

*\*L'unique requête non-200 est la sonde initiale `POST /auth/login` dans `setup()` avant création du compte de test (`checks` : `100 %` sur `77 520` assertions).*

## Interprétation

- **Gains de latence (`p95`) :** **6,4×** plus rapide sur Gold (`132,35 ms` → **`20,82 ms`**) et **7,0×** sur Silver (`95,62 ms` → **`13,63 ms`**) — Redis (TTL `300s`) sert les lectures répétées en mémoire sans re-exécuter les `find()` / `countDocuments()` MongoDB.
- **Gain de débit (`+57,9 %`) :** la baisse de latence réduit la durée d'itération (`~460 ms` → `367,8 ms` avec `sleep(0.3)`), permettant aux mêmes 40 VUs de traiter `4 845` itérations au lieu de `3 063`.
- **Résilience :** lorsque Redis est inaccessible (`REDIS_PORT=6399`), `RedisCacheService` bascule proprement sur MongoDB sans aucune erreur applicative.

> **Artefacts :** [`summary-no-redis.json`](summary-no-redis.json) · [`summary-redis.json`](summary-redis.json) *(`setup_data.token` caviardé)*
