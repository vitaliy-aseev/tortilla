import importlib.util
import sys
import time
import unittest
from pathlib import Path
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location("tortilla_generator", ROOT / "generator" / "run.py")
run = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(run)


class GeneratorRegressionTests(unittest.TestCase):
    def setUp(self):
        run._TMDB_CACHE.clear()
        run._TMDB_CALLS = 0
        run._TMDB_ACCEPTED = 0
        run._TMDB_DEBUG_LEFT = 0

    def test_year_from_name_returns_full_year(self):
        self.assertEqual(run.year_from_name("Фильм (2026) WEB-DL"), "2026")
        self.assertEqual(run.year_from_name("Фильм без года"), "")

    def test_group_key_uses_stored_tmdb_id(self):
        row = {"_id": 1300968, "btih": "aaaa", "rid": "1", "name": "x", "size": "1 GB"}
        self.assertEqual(run.group_key(row, None), "tmdb:1300968")
        self.assertEqual(run.group_key({"btih": "aaaa"}, None), "btih:aaaa")

    def test_build_item_omits_unknown_quality_and_voice(self):
        item = run.build_item(
            None,
            [{"name": "Фильм (2026) WEB-DL 1080p", "source": "Rutor", "link": "/x", "btih": "b"}],
            "movie",
            item_fields={"_id": 1, "_media_type": "movie"},
        )
        torrent = item["torrent"][0]
        self.assertIn("quality", torrent)
        self.assertNotIn("voice", torrent)

    def test_network_failure_is_not_cached(self):
        run.TMDB_KEY = "test-key"
        with patch.object(run, "tmdb_get", return_value=None):
            self.assertIsNone(run.tmdb_match("Фильм (2026)", "movie"))
        self.assertEqual(run._TMDB_CACHE, {})

    def test_tmdb_miss_is_cached_with_ttl(self):
        run.TMDB_KEY = "test-key"
        with patch.object(run, "tmdb_get", return_value={"results": []}) as get:
            self.assertIsNone(run.tmdb_match("Фильм (2026)", "movie"))
            calls_after_first = get.call_count
            self.assertIsNone(run.tmdb_match("Фильм (2026)", "movie"))
            self.assertEqual(get.call_count, calls_after_first)  # within TTL: no new calls
            miss = next(iter(run._TMDB_CACHE.values()))
            self.assertTrue(miss.get("_miss"))
            miss["_at"] = int(time.time()) - run._TMDB_MISS_TTL - 1
            self.assertIsNone(run.tmdb_match("Фильм (2026)", "movie"))
            self.assertGreater(get.call_count, calls_after_first)  # expired: retried


if __name__ == "__main__":
    unittest.main()
