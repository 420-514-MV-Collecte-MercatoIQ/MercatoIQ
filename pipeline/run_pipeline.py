#!/usr/bin/env python3
import argparse
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

PIPELINE_DIR = Path(__file__).resolve().parent
if str(PIPELINE_DIR) not in sys.path:
    sys.path.insert(0, str(PIPELINE_DIR))

from bronze.bronze_ingest import run_bronze_layer
from config import (
    BACKUP_DATA_DIR,
    BRONZE_DATASETS,
    BRONZE_STORAGE,
    GOLD_COLLECTIONS,
    SILVER_COLLECTIONS,
    get_db,
)
from gold.gold_layer import run_gold_layer
from silver.silver_transform import run_silver_layer


def reset_layer_collections(db, layer: str) -> list[str]:
    """Drop pipeline collections for the selected layer(s) to reclaim storage and remove stale seasons."""
    collections_to_drop: list[str] = []
    if layer in ("all", "bronze"):
        collections_to_drop.extend(meta["collection"] for meta in BRONZE_DATASETS.values())
    if layer in ("all", "silver"):
        collections_to_drop.extend(SILVER_COLLECTIONS.values())
    if layer in ("all", "gold"):
        collections_to_drop.extend(GOLD_COLLECTIONS.values())

    existing = set(db.list_collection_names())
    dropped = []
    for name in collections_to_drop:
        if name in existing:
            db.drop_collection(name)
            dropped.append(name)
            print(f"[reset] dropped collection {name}")
    return dropped


def parse_args():
    parser = argparse.ArgumentParser(
        description="MercatoIQ Data Pipeline Orchestrator (Bronze -> Silver -> Gold)"
    )
    parser.add_argument(
        "--trigger",
        choices=["cron", "manual", "crud"],
        default="manual",
        help="What triggered this pipeline run",
    )
    parser.add_argument(
        "--layer",
        choices=["all", "bronze", "silver", "gold"],
        default="all",
        help="Which medallion layer(s) to run",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Skip CDN downloads and read strictly from pipeline/backup_data/",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=None,
        help="Optional max rows per dataset (handy for quick dev tests)",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Drop selected layer collections before running to reclaim storage and remove stale seasons",
    )
    parser.add_argument(
        "--bronze-storage",
        choices=["local", "r2", "mongo"],
        default=BRONZE_STORAGE,
        help="Where raw Bronze data lives: 'r2' (Cloudflare R2 + Mongo ref tables), 'local' (disk archives), or 'mongo' (all bronze_* collections)",
    )
    return parser.parse_args()


def main():
    args = parse_args()
    run_id = str(uuid.uuid4())
    started_at = datetime.now(timezone.utc)
    t0 = time.perf_counter()

    BACKUP_DATA_DIR.mkdir(parents=True, exist_ok=True)
    db = get_db()

    dropped_collections = (
        reset_layer_collections(db, args.layer) if args.reset else []
    )

    log_entry = {
        "run_id": run_id,
        "trigger_type": args.trigger,
        "layer": args.layer,
        "status": "running",
        "started_at": started_at,
        "duration_ms": 0,
        "records_processed": 0,
        "error_message": None,
        "details": {},
    }
    db.pipeline_logs.insert_one(log_entry)
    print(
        f"[MercatoIQ Pipeline] Run {run_id} started "
        f"(trigger={args.trigger}, layer={args.layer}, offline={args.offline})"
    )

    try:
        records_processed = 0
        details = {}

        if dropped_collections:
            details["dropped_collections"] = dropped_collections

        if args.layer in ("all", "bronze"):
            bronze_stats = run_bronze_layer(
                db=db,
                offline=args.offline,
                limit=args.limit,
                bronze_storage=args.bronze_storage,
            )
            records_processed += bronze_stats["total_processed"]
            details["bronze"] = bronze_stats["tables"]

        if args.layer in ("all", "silver"):
            silver_stats = run_silver_layer(
                db=db,
                bronze_storage=args.bronze_storage,
                offline=args.offline or args.bronze_storage in ("local", "r2"),
            )
            records_processed += silver_stats["total_processed"]
            details["silver"] = silver_stats["collections"]

        if args.layer in ("all", "gold"):
            gold_stats = run_gold_layer(db=db)
            records_processed += gold_stats["total_processed"]
            details["gold"] = gold_stats["collections"]

        duration_ms = int((time.perf_counter() - t0) * 1000)

        db.pipeline_logs.update_one(
            {"run_id": run_id},
            {
                "$set": {
                    "status": "success",
                    "duration_ms": duration_ms,
                    "records_processed": records_processed,
                    "details": details,
                    "completed_at": datetime.now(timezone.utc),
                }
            },
        )
        print(
            f"[MercatoIQ Pipeline] Run {run_id} finished in {duration_ms}ms "
            f"({records_processed} records)"
        )
        return 0

    except Exception as exc:
        duration_ms = int((time.perf_counter() - t0) * 1000)
        db.pipeline_logs.update_one(
            {"run_id": run_id},
            {
                "$set": {
                    "status": "failed",
                    "duration_ms": duration_ms,
                    "error_message": str(exc),
                    "completed_at": datetime.now(timezone.utc),
                }
            },
        )
        print(f"[MercatoIQ Pipeline] Run {run_id} failed: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
