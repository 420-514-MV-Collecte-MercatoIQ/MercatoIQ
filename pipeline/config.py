import os
from pathlib import Path
from dotenv import load_dotenv
from pymongo import MongoClient

# load root .env file
ROOT_DIR = Path(__file__).resolve().parent.parent
load_dotenv(ROOT_DIR / ".env")

MONGO_URI = os.getenv(
    "MONGO_URI",
    "mongodb://admin:mercatoiq_dev_pass@localhost:27017/mercatoiq?authSource=admin",
)
MONGO_DB_NAME = os.getenv("MONGO_DB_NAME", "mercatoiq")
# Bronze storage mode:
# - "local": keep raw .csv.gz archives on disk (or object storage) and only write tiny reference
#   tables (bronze_competitions, bronze_clubs) + Silver + Gold to MongoDB (fits 2015–2026 on Atlas M0).
# - "mongo": persist all 8 raw bronze_* collections in MongoDB (best for local Docker MongoDB).
BRONZE_STORAGE = os.getenv("PIPELINE_BRONZE_STORAGE", "local").strip().lower()
BRONZE_REFERENCE_TABLES = ("competitions", "clubs")

# Default to 2015 (11 full aligned seasons, ~390 MB Silver+Gold on Atlas M0 in local Bronze mode);
# set PIPELINE_MIN_SEASON=2012 on local Docker MongoDB for the full historical archive.
MIN_SEASON = int(os.getenv("PIPELINE_MIN_SEASON", "2015"))

BACKUP_DATA_DIR = Path(
    os.getenv("PIPELINE_BACKUP_DIR", str(Path(__file__).resolve().parent / "backup_data"))
).resolve()

# public cloudflare r2 cdn from dcaribou/transfermarkt-datasets
TRANSFERMARKT_CDN_BASE = os.getenv(
    "TRANSFERMARKT_CDN_BASE",
    "https://pub-e682421888d945d684bcae8890b0ec20.r2.dev/data",
)

# Top 5 European leagues + UEFA Champions League (Transfermarkt codes)
TARGET_COMPETITIONS = {
    "GB1": "Premier League",
    "ES1": "La Liga",
    "IT1": "Serie A",
    "L1": "Bundesliga",
    "FR1": "Ligue 1",
    "CL": "UEFA Champions League",
}

# datasets to pull into Mongo bronze layer (ordered so Top-5 clubs, games, and active players scope downstream tables)
BRONZE_DATASETS = {
    "competitions": {
        "filename": "competitions.csv.gz",
        "collection": "bronze_competitions",
        "unique_key": ["competition_id"],
    },
    "clubs": {
        "filename": "clubs.csv.gz",
        "collection": "bronze_clubs",
        "unique_key": ["club_id"],
    },
    "games": {
        "filename": "games.csv.gz",
        "collection": "bronze_games",
        "unique_key": ["game_id"],
    },
    "appearances": {
        "filename": "appearances.csv.gz",
        "collection": "bronze_appearances",
        "unique_key": ["appearance_id"],
    },
    "game_events": {
        "filename": "game_events.csv.gz",
        "collection": "bronze_game_events",
        "unique_key": ["game_event_id"],
    },
    "transfers": {
        "filename": "transfers.csv.gz",
        "collection": "bronze_transfers",
        "unique_key": ["transfer_id"],
    },
    "players": {
        "filename": "players.csv.gz",
        "collection": "bronze_players",
        "unique_key": ["player_id"],
    },
    "player_valuations": {
        "filename": "player_valuations.csv.gz",
        "collection": "bronze_player_valuations",
        "unique_key": ["player_id", "date"],
    },
}

SILVER_COLLECTIONS = {
    "players": "silver_players",
    "appearances": "silver_appearances",
    "transfers": "silver_transfers",
}

GOLD_COLLECTIONS = {
    "club_roi": "gold_club_transfer_roi",
    "ucl_vs_domestic": "gold_ucl_vs_domestic",
    "undervalued_scouting": "gold_undervalued_scouting",
    "super_subs": "gold_super_subs",
}


def get_db():
    """Returns a connected MongoDB database handle for MercatoIQ."""
    client = MongoClient(MONGO_URI, serverSelectionTimeoutMS=5000)
    return client[MONGO_DB_NAME]
