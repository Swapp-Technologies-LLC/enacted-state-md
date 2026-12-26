"""
Tests for sa49: water feed jurisdiction routing, leftover feed detection,
corrected_on updated timestamps, and feed-value gates in enacted-state-md.
"""

import hashlib
import json
import os
import sys
import unittest
from pathlib import Path
import tempfile
import yaml

REPO_DIR = Path(__file__).resolve().parent.parent
if str(REPO_DIR) not in sys.path:
    sys.path.insert(0, str(REPO_DIR))

import generate_feeds

FIXTURE_SHA = hashlib.sha256(b"fixture").hexdigest()


def _write_measurement_record(
    repo_root: Path,
    system_slug: str = "test_system",
    stem: str = "lead_tap_2025",
    extra_fm: dict = None,
    omit_keys: tuple = (),
):
    fm = {
        "record_type": "measurement",
        "source_title": "Test Water Report",
        "source_agency": "Test Water Utility",
        "jurisdiction": "md/anne_arundel",
        "system": "Test System",
        "parameter": "Lead",
        "value": "6.34",
        "unit": "µg/L",
        "reporting_period": "2025",
        "determination": {
            "status": "no_violation_reported",
            "quote": "Violation: No",
            "source_page": "Page 1",
        },
        "governing_limit": {
            "value": "15",
            "unit": "µg/L",
            "citation": "Test Rule",
            "compliance_date": "In force",
            "basis": "Test basis",
            "limit_status": "In force",
        },
        "primary_source_url": "https://example.invalid/water-report.pdf",
        "source_sha256": FIXTURE_SHA,
        "source_fetched_at": "2026-09-14T20:04:50.000000+00:00",
        "topic": "water",
        "topics": ["water"],
    }
    if extra_fm:
        fm.update(extra_fm)
    for k in omit_keys:
        fm.pop(k, None)

    target_dir = repo_root / "water" / "measurements" / system_slug
    target_dir.mkdir(parents=True, exist_ok=True)
    rec_path = target_dir / f"{stem}.md"
    content = "---\n" + yaml.safe_dump(fm, sort_keys=False, allow_unicode=True) + "---\n\n# Test fixture\n"
    rec_path.write_text(content, encoding="utf-8")
    return rec_path


class TestTaskAGenerateFeeds(unittest.TestCase):
    def test_measurement_jurisdiction_routed_from_jurisdiction_field(self):
        with tempfile.TemporaryDirectory() as td:
            repo_root = Path(td) / "repo"
            feeds_dir = repo_root / "feeds"
            _write_measurement_record(
                repo_root,
                system_slug="test_aa",
                stem="lead_tap_2025",
                extra_fm={"jurisdiction": "md/anne_arundel"},
            )
            generate_feeds.generate_all_feeds(repo_base=str(repo_root), feeds_dir=str(feeds_dir))

            aa_json = feeds_dir / "anne_arundel" / "water.json"
            aa_atom = feeds_dir / "anne_arundel" / "water.atom"
            self.assertTrue(aa_json.is_file(), "Expected anne_arundel/water.json to be written")
            self.assertTrue(aa_atom.is_file(), "Expected anne_arundel/water.atom to be written")
            self.assertFalse((feeds_dir / "statewide").exists(), "Must not route to statewide")

            doc = json.loads(aa_json.read_text(encoding="utf-8"))
            ids = [it["id"] for it in doc["items"]]
            self.assertIn("water/measurements/test_aa/lead_tap_2025", ids)
            atom_txt = aa_atom.read_text(encoding="utf-8")
            self.assertIn("water/measurements/test_aa/lead_tap_2025", atom_txt)

    def test_measurement_missing_or_unknown_jurisdiction_raises(self):
        # Missing jurisdiction and jurisdictions
        with tempfile.TemporaryDirectory() as td:
            repo_root = Path(td) / "repo"
            _write_measurement_record(repo_root, omit_keys=("jurisdiction",))
            with self.assertRaises(ValueError):
                generate_feeds.load_all_verified_items(str(repo_root))

        # Unknown jurisdiction value
        with tempfile.TemporaryDirectory() as td:
            repo_root = Path(td) / "repo"
            _write_measurement_record(repo_root, extra_fm={"jurisdiction": "md/not_a_county"})
            with self.assertRaises(ValueError):
                generate_feeds.load_all_verified_items(str(repo_root))

        # Unknown entry inside jurisdictions list
        with tempfile.TemporaryDirectory() as td:
            repo_root = Path(td) / "repo"
            _write_measurement_record(repo_root, extra_fm={"jurisdictions": ["not_a_county"]})
            with self.assertRaises(ValueError):
                generate_feeds.load_all_verified_items(str(repo_root))

    def test_leftover_feed_file_raises(self):
        for ext in ("json", "atom"):
            with tempfile.TemporaryDirectory() as td:
                repo_root = Path(td) / "repo"
                feeds_dir = repo_root / "feeds"
                stale_dir = feeds_dir / "stale_dir"
                stale_dir.mkdir(parents=True, exist_ok=True)
                orphan = stale_dir / f"orphan.{ext}"
                orphan.write_text("{}", encoding="utf-8")
                _write_measurement_record(repo_root, extra_fm={"jurisdiction": "md/anne_arundel"})
                with self.assertRaises(RuntimeError) as ctx:
                    generate_feeds.generate_all_feeds(repo_base=str(repo_root), feeds_dir=str(feeds_dir))
                self.assertIn(f"stale_dir/orphan.{ext}", str(ctx.exception))

    def test_corrected_on_updates_updated_keeps_published(self):
        with tempfile.TemporaryDirectory() as td:
            repo_root = Path(td) / "repo"
            _write_measurement_record(
                repo_root,
                system_slug="test_corr_later",
                extra_fm={
                    "source_fetched_at": "2026-09-14T20:04:50.000000+00:00",
                    "corrected_on": "2026-11-03",
                },
            )
            items = generate_feeds.load_all_verified_items(str(repo_root))
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["published"], "2026-09-14T00:00:00Z")
            self.assertEqual(items[0]["updated"], "2026-11-03T00:00:00Z")

        # Earlier corrected_on must not move updated backward
        with tempfile.TemporaryDirectory() as td:
            repo_root = Path(td) / "repo"
            _write_measurement_record(
                repo_root,
                system_slug="test_corr_earlier",
                extra_fm={
                    "source_fetched_at": "2026-09-14T20:04:50.000000+00:00",
                    "corrected_on": "2026-08-01",
                },
            )
            items = generate_feeds.load_all_verified_items(str(repo_root))
            self.assertEqual(len(items), 1)
            self.assertEqual(items[0]["published"], "2026-09-14T00:00:00Z")
            self.assertEqual(items[0]["updated"], "2026-09-14T00:00:00Z")


if __name__ == "__main__":
    unittest.main()
