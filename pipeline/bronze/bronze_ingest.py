from datetime import datetime, timezone
import math
from pathlib import Path
import pandas as pd
from pymongo import ASCENDING, UpdateOne
from pymongo.errors import BulkWriteError
from config import (
    BRONZE_DATASETS,
    BRONZE_REFERENCE_TABLES,
    BRONZE_STORAGE,
    MIN_SEASON,
    TARGET_COMPETITIONS,
    get_db,
)
from bronze.downloader import get_dataset_file
from bronze.r2_storage import upload_bronze_file


# minimum columns expected in each raw file so we catch broken csvs early
REQUIRED_COLUMNS = {
    "competitions": ["competition_id", "name"],
    "clubs": ["club_id", "name"],
    "players": ["player_id", "name"],
    "games": ["game_id", "competition_id", "season"],
    "appearances": ["appearance_id", "game_id", "player_id", "competition_id"],
    "game_events": ["game_event_id", "game_id", "minute", "type"],
    "player_valuations": ["player_id", "date", "market_value_in_eur"],
    "transfers": ["player_id", "transfer_date", "from_club_id", "to_club_id"],
}

TARGET_COMP_IDS = set(TARGET_COMPETITIONS.keys())


def ensure_bronze_indexes(db, tables=None):
    """Make sure every selected bronze collection has a unique index on its source ID."""
    selected = set(tables) if tables is not None else set(BRONZE_DATASETS.keys())
    for name, meta in BRONZE_DATASETS.items():
        if name not in selected:
            continue
        col = db[meta["collection"]]
        key_spec = [(field, ASCENDING) for field in meta["unique_key"]]
        col.create_index(key_spec, unique=True)
        print(f"[bronze] unique index ready on {meta['collection']} -> {meta['unique_key']}")


def make_transfer_id(row: dict) -> str:
    """
    transfers.csv doesn't come with a transfer_id column from transfermarkt,
    so we build a deterministic key from player + date + clubs to keep upserts idempotent.
    """
    pid = row.get("player_id")
    tdate = row.get("transfer_date")
    from_cid = row.get("from_club_id")
    to_cid = row.get("to_club_id")
    if pid is None or not tdate:
        return ""
    return f"{pid}_{tdate}_{from_cid}_{to_cid}"


def _clean_value(val):
    if val is None:
        return None
    if isinstance(val, float) and math.isnan(val):
        return None
    if pd.isna(val):
        return None
    if isinstance(val, str):
        stripped = val.strip()
        return stripped if stripped != "" else None
    return val


def prepare_bronze_doc(raw_row: dict, dataset_name: str, source_label: str = "remote"):
    """Clean NaNs, attach transfer_id if needed, and verify primary key exists."""
    doc = {k: _clean_value(v) for k, v in raw_row.items()}

    if dataset_name == "transfers" and not doc.get("transfer_id"):
        tid = make_transfer_id(doc)
        doc["transfer_id"] = tid if tid else None

    unique_keys = BRONZE_DATASETS[dataset_name]["unique_key"]
    for key in unique_keys:
        if doc.get(key) is None:
            return None

    doc["_ingested_at"] = datetime.now(timezone.utc)
    doc["_source"] = source_label
    return doc


def validate_columns(columns, dataset_name: str):
    expected = set(REQUIRED_COLUMNS.get(dataset_name, []))
    missing = expected - set(columns)
    if missing:
        raise ValueError(
            f"Dataset '{dataset_name}' is missing required columns: {sorted(missing)}"
        )


def filter_chunk(
    df: pd.DataFrame,
    dataset_name: str,
    valid_game_ids=None,
    valid_club_ids=None,
    valid_player_ids=None,
) -> pd.DataFrame:
    """Keep Top 5 leagues + UCL from MIN_SEASON onwards so we don't load unrelated leagues."""
    min_date_str = f"{MIN_SEASON}-01-01"

    if dataset_name == "competitions":
        return df[df["competition_id"].isin(TARGET_COMP_IDS)]

    if dataset_name == "games":
        season_num = pd.to_numeric(df["season"], errors="coerce")
        return df[(df["competition_id"].isin(TARGET_COMP_IDS)) & (season_num >= MIN_SEASON)]

    if dataset_name == "appearances":
        if valid_game_ids:
            game_ids = pd.to_numeric(df["game_id"], errors="coerce")
            return df[
                (df["competition_id"].isin(TARGET_COMP_IDS))
                & (game_ids.isin(valid_game_ids))
            ]
        dates = df["date"].astype(str)
        return df[(df["competition_id"].isin(TARGET_COMP_IDS)) & (dates >= min_date_str)]

    if dataset_name == "game_events":
        if valid_game_ids:
            game_ids = pd.to_numeric(df["game_id"], errors="coerce")
            return df[game_ids.isin(valid_game_ids)]
        dates = df["date"].astype(str)
        return df[dates >= min_date_str]

    if dataset_name == "transfers":
        dates = df["transfer_date"].astype(str)
        mask = dates >= min_date_str
        if valid_club_ids:
            from_ids = pd.to_numeric(df["from_club_id"], errors="coerce")
            to_ids = pd.to_numeric(df["to_club_id"], errors="coerce")
            mask = mask & (from_ids.isin(valid_club_ids) | to_ids.isin(valid_club_ids))
        return df[mask]

    if dataset_name == "players":
        if valid_player_ids:
            player_ids = pd.to_numeric(df["player_id"], errors="coerce")
            mask = player_ids.isin(valid_player_ids)
            if "current_club_domestic_competition_id" in df.columns:
                mask = mask | df["current_club_domestic_competition_id"].isin(TARGET_COMP_IDS)
            return df[mask]
        return df

    if dataset_name == "player_valuations":
        dates = df["date"].astype(str)
        mask = dates >= min_date_str
        if valid_player_ids:
            player_ids = pd.to_numeric(df["player_id"], errors="coerce")
            mask = mask & player_ids.isin(valid_player_ids)
        return df[mask]

    return df


def _extract_int_ids(series: pd.Series) -> set[int]:
    return set(pd.to_numeric(series, errors="coerce").dropna().astype(int).tolist())


def ingest_dataset(
    db,
    dataset_name: str,
    offline: bool = False,
    batch_size: int = 5000,
    limit: int = None,
    valid_game_ids=None,
    valid_club_ids=None,
    valid_player_ids=None,
) -> dict:
    """Read a single CSV/GZ in chunks and bulk upsert it into its bronze_* collection."""
    meta = BRONZE_DATASETS[dataset_name]
    col = db[meta["collection"]]
    unique_keys = meta["unique_key"]

    file_path, source_label = get_dataset_file(dataset_name, offline=offline)

    total_read = 0
    total_upserted = 0
    skipped = 0
    columns_checked = False
    collected_game_ids: set[int] = set()
    collected_club_ids: set[int] = set()
    collected_player_ids: set[int] = set()
    use_fast_insert = col.estimated_document_count() == 0
    seen_keys = set()

    # read in chunks otherwise appearances / game_events eat way too much ram
    reader = pd.read_csv(file_path, chunksize=batch_size, low_memory=False)
    for chunk in reader:
        if not columns_checked:
            validate_columns(chunk.columns, dataset_name)
            columns_checked = True

        filtered = filter_chunk(
            chunk,
            dataset_name,
            valid_game_ids=valid_game_ids,
            valid_club_ids=valid_club_ids,
            valid_player_ids=valid_player_ids,
        )
        if filtered.empty:
            continue

        if limit is not None:
            remaining = limit - total_read
            if remaining <= 0:
                break
            filtered = filtered.iloc[:remaining]

        if dataset_name == "clubs" and "domestic_competition_id" in filtered.columns:
            top5_clubs = filtered[filtered["domestic_competition_id"].isin(TARGET_COMP_IDS)]
            collected_club_ids.update(_extract_int_ids(top5_clubs["club_id"]))
        elif dataset_name == "games":
            collected_game_ids.update(_extract_int_ids(filtered["game_id"]))
        elif dataset_name in ("appearances", "transfers", "players"):
            collected_player_ids.update(_extract_int_ids(filtered["player_id"]))

        # deduplicate keys inside the same batch before bulk_write (avoids E11000 errors)
        batch_docs = {}
        for raw_row in filtered.to_dict(orient="records"):
            total_read += 1
            doc = prepare_bronze_doc(raw_row, dataset_name, source_label=source_label)
            if doc is None:
                skipped += 1
                continue
            key_tuple = tuple(doc[k] for k in unique_keys)
            batch_docs[key_tuple] = doc

        if not batch_docs:
            continue

        if use_fast_insert:
            new_docs = []
            dupe_docs = []
            for key_tuple, doc in batch_docs.items():
                if key_tuple in seen_keys:
                    dupe_docs.append(doc)
                else:
                    seen_keys.add(key_tuple)
                    new_docs.append(doc)

            if new_docs:
                try:
                    res = col.insert_many(new_docs, ordered=False)
                    total_upserted += len(res.inserted_ids)
                except BulkWriteError as exc:
                    total_upserted += exc.details.get("nInserted", 0)
            if dupe_docs:
                ops = [
                    UpdateOne(
                        {k: doc[k] for k in unique_keys},
                        {"$set": doc},
                        upsert=True,
                    )
                    for doc in dupe_docs
                ]
                res = col.bulk_write(ops, ordered=False)
                total_upserted += res.upserted_count + res.modified_count
        else:
            ops = [
                UpdateOne(
                    {k: doc[k] for k in unique_keys},
                    {"$set": doc},
                    upsert=True,
                )
                for doc in batch_docs.values()
            ]
            res = col.bulk_write(ops, ordered=False)
            total_upserted += res.upserted_count + res.modified_count

        if limit is not None and total_read >= limit:
            break

    print(
        f"[bronze] {meta['collection']}: read={total_read}, "
        f"written={total_upserted}, skipped={skipped} (source={source_label})"
    )
    return {
        "collection": meta["collection"],
        "source": source_label,
        "file_path": str(file_path),
        "read": total_read,
        "written": total_upserted,
        "skipped": skipped,
        "collected_game_ids": collected_game_ids,
        "collected_club_ids": collected_club_ids,
        "collected_player_ids": collected_player_ids,
    }


def iter_filtered_bronze_chunks(
    dataset_name: str,
    offline: bool = True,
    chunk_size: int = 10000,
    valid_game_ids=None,
    valid_club_ids=None,
    valid_player_ids=None,
    usecols=None,
):
    """Stream filtered DataFrame chunks directly from a local/cached Bronze CSV/GZ file."""
    file_path, _ = get_dataset_file(dataset_name, offline=offline)
    columns_checked = False
    reader = pd.read_csv(file_path, chunksize=chunk_size, low_memory=False, usecols=usecols)
    for chunk in reader:
        if not columns_checked and usecols is None:
            validate_columns(chunk.columns, dataset_name)
            columns_checked = True
        filtered = filter_chunk(
            chunk,
            dataset_name,
            valid_game_ids=valid_game_ids,
            valid_club_ids=valid_club_ids,
            valid_player_ids=valid_player_ids,
        )
        if filtered.empty:
            continue
        if dataset_name == "transfers" and "transfer_id" not in filtered.columns:
            filtered = filtered.copy()
            filtered["transfer_id"] = [
                make_transfer_id(r) for r in filtered.to_dict(orient="records")
            ]
        yield filtered


def load_filtered_bronze_df(
    dataset_name: str,
    offline: bool = True,
    chunk_size: int = 20000,
    valid_game_ids=None,
    valid_club_ids=None,
    valid_player_ids=None,
    usecols=None,
) -> pd.DataFrame:
    """Load a filtered Bronze dataset from disk into a single DataFrame."""
    frames = list(
        iter_filtered_bronze_chunks(
            dataset_name,
            offline=offline,
            chunk_size=chunk_size,
            valid_game_ids=valid_game_ids,
            valid_club_ids=valid_club_ids,
            valid_player_ids=valid_player_ids,
            usecols=usecols,
        )
    )
    if not frames:
        return pd.DataFrame()
    return pd.concat(frames, ignore_index=True)


def run_bronze_layer(
    db=None,
    offline: bool = False,
    limit: int = None,
    tables=None,
    bronze_storage: str | None = None,
) -> dict:
    """Run Bronze ingestion for all configured datasets (or a subset)."""
    if db is None:
        db = get_db()

    storage_mode = (bronze_storage or BRONZE_STORAGE).strip().lower()
    selected = tables if tables else list(BRONZE_DATASETS.keys())

    if storage_mode in ("local", "r2"):
        mongo_tables = [name for name in selected if name in BRONZE_REFERENCE_TABLES]
        ensure_bronze_indexes(db, tables=mongo_tables)
        summary = {"total_processed": 0, "bronze_storage": storage_mode, "tables": {}}
        for name in selected:
            if name in BRONZE_REFERENCE_TABLES:
                stats = ingest_dataset(db, dataset_name=name, offline=offline, limit=limit)
                stats.pop("collected_game_ids", None)
                stats.pop("collected_club_ids", None)
                stats.pop("collected_player_ids", None)
                resolved_path = stats.pop("file_path", None)
                if storage_mode == "r2":
                    upload_path = (
                        Path(resolved_path)
                        if resolved_path
                        else get_dataset_file(name, offline=offline)[0]
                    )
                    stats["storage"] = "r2"
                    stats["r2_uri"] = upload_bronze_file(upload_path, name)
                summary["tables"][name] = stats
                summary["total_processed"] += stats["read"]
            else:
                file_path, source_label = get_dataset_file(name, offline=offline)
                table_entry = {
                    "collection": BRONZE_DATASETS[name]["collection"],
                    "source": source_label,
                    "storage": storage_mode,
                    "read": 0,
                    "written": 0,
                    "skipped": 0,
                }
                if storage_mode == "r2":
                    table_entry["r2_uri"] = upload_bronze_file(file_path, name)
                else:
                    print(
                        f"[bronze] local archive ready for {name}: {file_path.name} "
                        f"(source={source_label}, skipped Mongo write)"
                    )
                summary["tables"][name] = table_entry
        return summary

    ensure_bronze_indexes(db, tables=selected)

    summary = {"total_processed": 0, "bronze_storage": "mongo", "tables": {}}
    valid_game_ids: set[int] = set()
    valid_club_ids: set[int] = set()
    valid_player_ids: set[int] = set()

    for name in selected:
        stats = ingest_dataset(
            db,
            dataset_name=name,
            offline=offline,
            limit=limit,
            valid_game_ids=valid_game_ids
            if name in ("appearances", "game_events")
            else None,
            valid_club_ids=valid_club_ids if name == "transfers" else None,
            valid_player_ids=valid_player_ids
            if name in ("players", "player_valuations")
            else None,
        )
        if name == "clubs":
            valid_club_ids.update(stats["collected_club_ids"])
        elif name == "games":
            valid_game_ids.update(stats["collected_game_ids"])
        elif name in ("appearances", "transfers", "players"):
            valid_player_ids.update(stats["collected_player_ids"])

        # don't dump huge sets or local paths into pipeline_logs
        stats.pop("collected_game_ids", None)
        stats.pop("collected_club_ids", None)
        stats.pop("collected_player_ids", None)
        stats.pop("file_path", None)
        summary["tables"][name] = stats
        summary["total_processed"] += stats["read"]

    return summary


if __name__ == "__main__":
    run_bronze_layer()
