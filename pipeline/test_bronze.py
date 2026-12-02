import math
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import MagicMock, patch
import pandas as pd

# allow running directly from repo root or pipeline/
sys.path.insert(0, str(Path(__file__).resolve().parent))

import bronze_ingest
import downloader
import run_pipeline


class TestBronzeIngestion(unittest.TestCase):
    def test_make_transfer_id_is_deterministic(self):
        row = {
            "player_id": 12345,
            "transfer_date": "2024-07-01",
            "from_club_id": 10,
            "to_club_id": 20,
        }
        tid1 = bronze_ingest.make_transfer_id(row)
        tid2 = bronze_ingest.make_transfer_id(dict(row))
        self.assertEqual(tid1, "12345_2024-07-01_10_20")
        self.assertEqual(tid1, tid2)

    def test_prepare_bronze_doc_cleans_nan_and_adds_transfer_id(self):
        raw = {
            "player_id": 467994,
            "transfer_date": "2025-06-30",
            "from_club_id": 5621,
            "to_club_id": 749,
            "transfer_fee": float("nan"),
            "player_name": "  Luca Belardinelli  ",
        }
        doc = bronze_ingest.prepare_bronze_doc(raw, "transfers", source_label="local_backup")
        self.assertIsNotNone(doc)
        self.assertEqual(doc["transfer_id"], "467994_2025-06-30_5621_749")
        self.assertIsNone(doc["transfer_fee"])
        self.assertEqual(doc["player_name"], "Luca Belardinelli")
        self.assertEqual(doc["_source"], "local_backup")
        self.assertIn("_ingested_at", doc)

    def test_prepare_bronze_doc_skips_missing_primary_key(self):
        raw = {
            "appearance_id": None,
            "game_id": 999,
            "player_id": 10,
            "competition_id": "CL",
        }
        doc = bronze_ingest.prepare_bronze_doc(raw, "appearances")
        self.assertIsNone(doc)

    def test_validate_columns_raises_on_missing(self):
        with self.assertRaises(ValueError):
            bronze_ingest.validate_columns(["game_id", "season"], "games")

    def test_downloader_falls_back_to_local_backup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            tmp_path = Path(tmpdir)
            backup_file = tmp_path / "clubs.csv"
            backup_file.write_text("club_id,name\n1,Real Madrid\n", encoding="utf-8")

            with patch.object(downloader, "download_dataset", side_effect=ConnectionError("cdn down")):
                path, source = downloader.get_dataset_file("clubs", backup_dir=tmp_path, offline=False)
                self.assertEqual(path, backup_file)
                self.assertEqual(source, "local_backup")

    def test_offline_mode_raises_if_no_backup(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with self.assertRaises(FileNotFoundError):
                downloader.get_dataset_file("clubs", backup_dir=Path(tmpdir), offline=True)

    def test_filter_chunk_appearances_uses_valid_game_ids(self):
        df = pd.DataFrame(
            [
                {"appearance_id": "a1", "game_id": 100, "competition_id": "FR1", "date": "2022-08-15"},
                {"appearance_id": "a2", "game_id": 99, "competition_id": "FR1", "date": "2022-03-10"},
                {"appearance_id": "a3", "game_id": 100, "competition_id": "NL1", "date": "2022-08-15"},
            ]
        )
        filtered = bronze_ingest.filter_chunk(df, "appearances", valid_game_ids={100})
        self.assertEqual(filtered["appearance_id"].tolist(), ["a1"])

    def test_filter_chunk_scopes_transfers_players_and_valuations_to_top5(self):
        transfers_df = pd.DataFrame(
            [
                {"player_id": 1, "transfer_date": "2024-07-01", "from_club_id": 10, "to_club_id": 999},
                {"player_id": 2, "transfer_date": "2024-07-01", "from_club_id": 888, "to_club_id": 999},
            ]
        )
        t_filtered = bronze_ingest.filter_chunk(transfers_df, "transfers", valid_club_ids={10})
        self.assertEqual(t_filtered["player_id"].tolist(), [1])

        players_df = pd.DataFrame(
            [
                {"player_id": 1, "name": "Active", "current_club_domestic_competition_id": "NL1"},
                {"player_id": 2, "name": "Squad", "current_club_domestic_competition_id": "FR1"},
                {"player_id": 3, "name": "Unrelated", "current_club_domestic_competition_id": "TR1"},
            ]
        )
        p_filtered = bronze_ingest.filter_chunk(players_df, "players", valid_player_ids={1})
        self.assertEqual(p_filtered["player_id"].tolist(), [1, 2])

        vals_df = pd.DataFrame(
            [
                {"player_id": 1, "date": "2024-06-01", "market_value_in_eur": 5_000_000},
                {"player_id": 3, "date": "2024-06-01", "market_value_in_eur": 1_000_000},
            ]
        )
        v_filtered = bronze_ingest.filter_chunk(vals_df, "player_valuations", valid_player_ids={1, 2})
        self.assertEqual(v_filtered["player_id"].tolist(), [1])

    def test_reset_layer_collections_preserves_users_and_logs(self):
        mock_db = MagicMock()
        mock_db.list_collection_names.return_value = [
            "bronze_players",
            "silver_players",
            "gold_club_transfer_roi",
            "users",
            "pipeline_logs",
        ]
        dropped = run_pipeline.reset_layer_collections(mock_db, "all")
        self.assertIn("bronze_players", dropped)
        self.assertIn("silver_players", dropped)
        self.assertIn("gold_club_transfer_roi", dropped)
        self.assertNotIn("users", dropped)
        self.assertNotIn("pipeline_logs", dropped)
        self.assertEqual(mock_db.drop_collection.call_count, 3)

    def test_run_bronze_layer_local_mode_only_writes_reference_tables(self):
        mock_db = MagicMock()
        ingested_tables = []

        def fake_ingest(db, dataset_name, **kwargs):
            ingested_tables.append(dataset_name)
            return {
                "collection": f"bronze_{dataset_name}",
                "source": "local_backup",
                "read": 1,
                "written": 1,
                "skipped": 0,
                "collected_game_ids": set(),
                "collected_club_ids": set(),
                "collected_player_ids": set(),
            }

        with (
            patch.object(bronze_ingest, "ingest_dataset", side_effect=fake_ingest),
            patch.object(
                bronze_ingest,
                "get_dataset_file",
                side_effect=lambda name, offline=False: (Path(f"{name}.csv.gz"), "local_backup"),
            ),
        ):
            summary = bronze_ingest.run_bronze_layer(
                db=mock_db, offline=True, bronze_storage="local"
            )

        self.assertEqual(summary["bronze_storage"], "local")
        self.assertEqual(ingested_tables, ["competitions", "clubs"])
        self.assertEqual(summary["tables"]["appearances"]["storage"], "local")
        self.assertEqual(summary["tables"]["appearances"]["written"], 0)


if __name__ == "__main__":
    unittest.main()
