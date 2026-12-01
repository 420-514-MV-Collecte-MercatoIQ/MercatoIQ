# Tests de charge MercatoIQ (`k6`)

Évalue les performances des endpoints analytiques Gold (`/analytics/kpis`, `/analytics/club-roi`, `/analytics/scouting-u23`, `/analytics/ucl-vs-domestic`, `/analytics/super-subs`), des lectures paginées Silver (`/players`, `/transfers`) et de `/health`.

## Prérequis

1. **Services Docker démarrés** (MongoDB 7 + Redis 7) :
   ```bash
   docker compose up -d
   ```
2. **Collections Silver et Gold peuplées** via le pipeline Python (`pipeline/run_pipeline.py`).
3. **Backend NestJS démarré** sur `http://localhost:3000` *(augmenter `THROTTLE_LIMIT` pendant le test de charge afin que `@nestjs/throttler` ne bloque pas à 100 req/min)* :
   ```bash
   cd backend && THROTTLE_LIMIT=100000 npm run start:prod
   ```
4. **Installer `k6`** : <https://grafana.com/docs/k6/latest/set-up/install-k6/>

## Exécution des tests de charge

```bash
# Cible par défaut : http://localhost:3000/api/v1, season=2024
k6 run tests/load/k6-analytics.js

# URL ou saison personnalisée
BASE_URL=http://localhost:3000/api/v1 SEASON=2023 k6 run tests/load/k6-analytics.js

# Exporter le résumé JSON pour comparer avec/sans cache Redis
k6 run --summary-export=tests/load/summary-redis.json tests/load/k6-analytics.js
```

## Seuils SLA cibles

| Métrique | Cible |
| :--- | :--- |
| Taux d'erreur (`http_req_failed`) | `< 1 %` |
| Latence `p95` Gold Analytics | `< 350 ms` |
| Latence `p95` lectures Silver | `< 500 ms` |
| Latence globale `p99` | `< 1200 ms` |

## Comparatif avec et sans cache Redis

Tests exécutés localement le **1er décembre 2026** (`k6 v0.55.0`, montée jusqu'à 40 VUs sur `1m25s` : `20s` montée → `45s` @ 40 VUs → `20s` descente, `THROTTLE_LIMIT=100000`, `202 914` documents Bronze / `35 000` documents Silver par collection / `8 232` documents Gold Q1–Q4) :

| Scénario | Requêtes totales | Débit (req/s) | Latence moyenne | Latence p50 | Latence p95 | Latence max | Taux d'erreur |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **MongoDB seul** (`REDIS_PORT=6399`, repli sans cache) | `24 506` | `287,72 req/s` | `35,03 ms` | `22,88 ms` | `108,52 ms` | `334,64 ms` | `0,0041 %` (`1/24506`)* |
| **MongoDB + Redis 7** (`BACK-05` activé) | `38 762` | **`454,25 req/s`** | **`8,12 ms`** | **`6,70 ms`** | **`20,82 ms`** | **`83,62 ms`** | **`0,0026 %`** (`1/38762`)* |

*\*L'unique requête non-200 dans chaque exécution correspond à la tentative initiale `POST /auth/login` dans `setup()` avant la création du compte de test jetable (`checks` : `100,00 %` de réussite sur les `77 520` assertions avec Redis activé).*

### Détail `p95` par groupe d'endpoints
- **Gold Analytics (`GET /analytics/*`) :** `132,35 ms` (`MongoDB seul`) → **`20,82 ms`** (`Redis 7`) — **`p95` 6,4× plus rapide**.
- **Lectures paginées Silver (`GET /players`, `GET /transfers`) :** `95,62 ms` (`MongoDB seul`) → **`13,63 ms`** (`Redis 7`) — **`p95` 7,0× plus rapide**.
- **Débit :** **`+57,9 %`** (`287,72` → `454,25 req/s`) avec **100 % des seuils SLA respectés** (`p95 < 350 ms` analytics, `p95 < 500 ms` silver, `http_req_failed < 1 %` ; l'export standard `k6 --summary-export` fournit `p90`, `p95` et `max`, donc `p99 <= max` : `334,64 ms` sans Redis / `83,62 ms` avec Redis, bien sous le seuil de `1200 ms`).
- **Artefacts :** [`tests/load/summary-no-redis.json`](summary-no-redis.json) et [`tests/load/summary-redis.json`](summary-redis.json) (`setup_data.token` caviardé).

### Interprétation des résultats
1. **Pourquoi Redis réduit le `p95` de 5,2× à 7,0× :** Sans Redis, chaque appel à `GET /analytics/*`, `GET /players` ou `GET /transfers` déclenche des requêtes Mongoose `find()` + `countDocuments()` (et `GET /analytics/kpis` interroge 7 collections Silver/Gold). Avec `BACK-05` activé, les lectures répétées sont servies directement depuis la mémoire Redis (TTL `300s`) en ~6–7 ms en médiane, évitant la charge de comptage et de tri sur MongoDB sous 40 utilisateurs simultanés.
2. **Pourquoi le débit augmente de `+57,9 %` :** Le scénario `k6-analytics.js` inclut une pause de `0,3s` (`sleep(0.3)`) par itération. Réduire la durée des 8 requêtes d'environ `460 ms` à `367,8 ms` permet aux mêmes 40 VUs de boucler `4 845` itérations contre `3 063` en 85 secondes, sans aucune erreur ni dépassement de délai.
3. **Tolérance aux pannes validée :** Le test de référence avec un port Redis injoignable (`REDIS_PORT=6399`) n'a généré aucune erreur HTTP inattendue, confirmant que `RedisCacheService` bascule proprement vers MongoDB lorsque Redis est indisponible.
4. **Limitation de débit vs capacité :** En production, `@nestjs/throttler` reste configuré à `100 req/min` par IP (`THROTTLE_LIMIT=100`) pour bloquer les abus ; le relèvement à `THROTTLE_LIMIT=100000` sert uniquement durant le test de charge afin de mesurer la capacité réelle de MongoDB et Redis plutôt que des rejets `429`.
