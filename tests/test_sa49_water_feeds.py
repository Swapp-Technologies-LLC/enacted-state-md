"""
Tests for sa49: water feed jurisdiction routing, leftover feed detection,
corrected_on updated timestamps, and feed-value gates in enacted-state-md.
"""

import hashlib
import json
import os
import shutil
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


def _copy_corpus_and_feeds(tmp_root: Path):
    dst_repo = tmp_root / "repo"
    shutil.copytree(REPO_DIR / "water" / "measurements", dst_repo / "water" / "measurements")
    shutil.copytree(REPO_DIR / "feeds", dst_repo / "feeds")
    return dst_repo, dst_repo / "feeds"


class TestTaskBFeedValueGate(unittest.TestCase):
    def test_clean_regenerated_feeds_pass(self):
        import verify_corpus_integrity as vci

        with tempfile.TemporaryDirectory() as td:
            repo_copy, feeds_copy = _copy_corpus_and_feeds(Path(td))
            errors = vci.verify_water_feed_values(str(repo_copy), str(feeds_copy))
            self.assertEqual(errors, [], f"Expected zero errors, got: {errors}")

    def test_crownsville_stale_lt_2_json_fails(self):
        import verify_corpus_integrity as vci

        with tempfile.TemporaryDirectory() as td:
            repo_copy, feeds_copy = _copy_corpus_and_feeds(Path(td))
            jf = feeds_copy / "anne_arundel" / "water.json"
            txt = jf.read_text(encoding="utf-8")
            self.assertIn("6.34 \\u00b5g/L", txt)
            jf.write_text(txt.replace("6.34 \\u00b5g/L", "<2.0 \\u00b5g/L", 1), encoding="utf-8")
            errors = vci.verify_water_feed_values(str(repo_copy), str(feeds_copy))
            self.assertTrue(errors, "Expected stale <2.0 µg/L in JSON to fail")
            joined = "\n".join(errors)
            self.assertIn("anne_arundel/water.json", joined)
            self.assertIn("aa_crownsville/lead_tap_2025", joined)
            self.assertIn("6.34 µg/L", joined)
            self.assertIn("<2.0 µg/L", joined)

    def test_crownsville_stale_lt_2_atom_only_fails(self):
        import verify_corpus_integrity as vci

        with tempfile.TemporaryDirectory() as td:
            repo_copy, feeds_copy = _copy_corpus_and_feeds(Path(td))
            af = feeds_copy / "anne_arundel" / "water.atom"
            txt = af.read_text(encoding="utf-8")
            self.assertIn("6.34 µg/L", txt)
            af.write_text(txt.replace("6.34 µg/L", "&lt;2.0 µg/L", 1), encoding="utf-8")
            errors = vci.verify_water_feed_values(str(repo_copy), str(feeds_copy))
            self.assertTrue(errors, "Expected stale &lt;2.0 µg/L in Atom to fail")
            joined = "\n".join(errors)
            self.assertIn("anne_arundel/water.atom", joined)
            self.assertIn("aa_crownsville/lead_tap_2025", joined)
            self.assertIn("6.34 µg/L", joined)
            self.assertIn("<2.0 µg/L", joined)

    def test_whole_number_boundary_rejects_digit_dot_lt_prefix(self):
        import verify_corpus_integrity as vci

        # JSON: 10.025 mg/L against 0.025 mg/L
        with tempfile.TemporaryDirectory() as td:
            repo_copy, feeds_copy = _copy_corpus_and_feeds(Path(td))
            jf = feeds_copy / "anne_arundel" / "water.json"
            txt = jf.read_text(encoding="utf-8")
            self.assertIn("0.025 mg/L", txt)
            jf.write_text(txt.replace("0.025 mg/L", "10.025 mg/L", 1), encoding="utf-8")
            errors = vci.verify_water_feed_values(str(repo_copy), str(feeds_copy))
            self.assertTrue(errors, "Expected 10.025 mg/L against 0.025 mg/L in JSON to fail")
            self.assertIn("aa_glen_burnie/copper_tap_2025", "\n".join(errors))

        # Atom: 10.025 mg/L against 0.025 mg/L
        with tempfile.TemporaryDirectory() as td:
            repo_copy, feeds_copy = _copy_corpus_and_feeds(Path(td))
            af = feeds_copy / "anne_arundel" / "water.atom"
            txt = af.read_text(encoding="utf-8")
            self.assertIn("0.025 mg/L", txt)
            af.write_text(txt.replace("0.025 mg/L", "10.025 mg/L", 1), encoding="utf-8")
            errors = vci.verify_water_feed_values(str(repo_copy), str(feeds_copy))
            self.assertTrue(errors, "Expected 10.025 mg/L against 0.025 mg/L in Atom to fail")
            self.assertIn("aa_glen_burnie/copper_tap_2025", "\n".join(errors))

        # Preceding digit, dot, or '<' must not match
        self.assertFalse(vci.feed_text_matches_expected("Value: 10.025 mg/L", "0.025 mg/L"))
        self.assertFalse(vci.feed_text_matches_expected("Value: .2.0 µg/L", "2.0 µg/L"))
        self.assertFalse(vci.feed_text_matches_expected("Value: <2.0 µg/L", "2.0 µg/L"))
        self.assertTrue(vci.feed_text_matches_expected("Value: <2.0 µg/L", "<2.0 µg/L"))
        self.assertTrue(vci.feed_text_matches_expected("Value: 0.025 mg/L.", "0.025 mg/L"))

    def test_missing_crownsville_from_county_or_topic_feed_fails(self):
        import verify_corpus_integrity as vci

        # Remove from county JSON
        with tempfile.TemporaryDirectory() as td:
            repo_copy, feeds_copy = _copy_corpus_and_feeds(Path(td))
            jf = feeds_copy / "anne_arundel" / "water.json"
            doc = json.loads(jf.read_text(encoding="utf-8"))
            doc["items"] = [it for it in doc["items"] if "aa_crownsville" not in it["id"]]
            jf.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            errors = vci.verify_water_feed_values(str(repo_copy), str(feeds_copy))
            self.assertTrue(errors, "Expected missing Crownsville in county JSON to fail")
            self.assertIn("anne_arundel/water.json", "\n".join(errors))
            self.assertIn("aa_crownsville/lead_tap_2025", "\n".join(errors))

        # Remove from county Atom
        with tempfile.TemporaryDirectory() as td:
            repo_copy, feeds_copy = _copy_corpus_and_feeds(Path(td))
            af = feeds_copy / "anne_arundel" / "water.atom"
            import re
            txt = af.read_text(encoding="utf-8")
            new_txt = re.sub(
                r"\s*<entry>.*?aa_crownsville/lead_tap_2025.*?</entry>",
                "",
                txt,
                flags=re.DOTALL,
            )
            self.assertNotEqual(txt, new_txt)
            af.write_text(new_txt, encoding="utf-8")
            errors = vci.verify_water_feed_values(str(repo_copy), str(feeds_copy))
            self.assertTrue(errors, "Expected missing Crownsville in county Atom to fail")
            self.assertIn("anne_arundel/water.atom", "\n".join(errors))

        # Remove from topic JSON
        with tempfile.TemporaryDirectory() as td:
            repo_copy, feeds_copy = _copy_corpus_and_feeds(Path(td))
            jf = feeds_copy / "topics" / "water.json"
            doc = json.loads(jf.read_text(encoding="utf-8"))
            doc["items"] = [it for it in doc["items"] if "aa_crownsville" not in it["id"]]
            jf.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            errors = vci.verify_water_feed_values(str(repo_copy), str(feeds_copy))
            self.assertTrue(errors, "Expected missing Crownsville in topics/water.json to fail")
            self.assertIn("topics/water.json", "\n".join(errors))

    def test_verifier_does_not_import_build_or_generate_feeds(self):
        src = (REPO_DIR / "verify_corpus_integrity.py").read_text(encoding="utf-8")
        for forbidden in ("import build", "from build", "import generate_feeds", "from generate_feeds"):
            self.assertNotIn(forbidden, src, f"verify_corpus_integrity.py must not contain '{forbidden}'")


if __name__ == "__main__":
    unittest.main()
