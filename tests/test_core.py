"""Testes do núcleo (rodam sem GUI): python3 -m unittest discover -s tests -t ."""
from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.renamer import (  # noqa: E402
    apply_folder_rename,
    apply_plan,
    build_name,
    plan_folder_rename,
    plan_renames,
)
from core.scanner import (  # noqa: E402
    Episode,
    parse_episode,
    parse_season_from_name,
    scan_folder,
)
from database.database import Database  # noqa: E402
from utils.validators import (  # noqa: E402
    is_english,
    is_portuguese,
    validate_filename,
    validate_piece_length,
    validate_tracker_url,
)


def touch(path: Path, size: int = 0) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "wb") as fh:
        fh.truncate(size)
    return path


class TestParser(unittest.TestCase):
    def test_sxxexx_variants(self):
        cases = {
            "Serie.S01E01.720p.WEB-DL.mkv": (1, 1),
            "Show.s02e13.mkv": (2, 13),
            "Show S03 E07 1080p.mkv": (3, 7),
            "Show.S10.E100.mkv": (10, 100),
        }
        for name, expected in cases.items():
            with self.subTest(name=name):
                season, ep, src = parse_episode(name)
                self.assertEqual((season, ep), expected)
                self.assertEqual(src, "SxxExx")

    def test_nxnn(self):
        self.assertEqual(parse_episode("Serie 1x05 - Episodio.mkv")[:2], (1, 5))

    def test_episode_only(self):
        season, ep, src = parse_episode("Serie - Cap 07 - Titulo.mp4")
        self.assertIsNone(season)
        self.assertEqual(ep, 7)
        self.assertEqual(src, "Ep")

    def test_unparsed(self):
        self.assertEqual(parse_episode("making-of-final.mkv")[:2], (None, None))

    def test_season_from_folder(self):
        self.assertEqual(parse_season_from_name("Temporada 2"), 2)
        self.assertEqual(parse_season_from_name("Season 1"), 1)
        self.assertEqual(parse_season_from_name("Show S03 720p"), 3)
        self.assertEqual(parse_season_from_name("(4ª Temporada)"), 4)
        self.assertIsNone(parse_season_from_name("Serie"))


class TestScanner(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.folder = self.root / "Serie S01 720p"
        self.folder.mkdir()
        for i in range(1, 4):
            touch(self.folder / f"serie.s01e0{i}.mkv", 100)
        touch(self.folder / "random-note.txt", 10)

    def tearDown(self):
        self.tmp.cleanup()

    def test_scan_basic(self):
        scan = scan_folder(self.folder)
        self.assertEqual(scan.series, "Serie")
        self.assertEqual(scan.season, 1)
        self.assertEqual([e.episode for e in scan.sorted_episodes()], [1, 2, 3])
        self.assertEqual(scan.duplicates, {})

    def test_duplicates_and_unparsed(self):
        touch(self.folder / "serie.s01e02.duplicate.mkv", 100)
        touch(self.folder / "sem-numero.mkv", 100)
        scan = scan_folder(self.folder)
        self.assertIn(2, scan.duplicates)
        self.assertEqual(len(scan.duplicates[2]), 2)
        self.assertEqual(len(scan.unparsed), 1)

    def test_min_size_filter(self):
        scan = scan_folder(self.folder, min_size=1000)
        self.assertEqual(scan.episodes, [])

    def test_invalid_folder(self):
        with self.assertRaises(NotADirectoryError):
            scan_folder(self.root / "nao-existe")


class TestRenamer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name) / "Serie S01"
        self.folder.mkdir()
        for i in range(1, 4):
            touch(self.folder / f"serie.s01e0{i}.mkv", 100)

    def tearDown(self):
        self.tmp.cleanup()

    def test_build_name_with_tags(self):
        ep = Episode(self.folder / "x.mkv", 100, 1, 1)
        name = build_name(
            ep, "Serie", 1, "{series}.S{season:02d}E{episode:02d}{tags}",
            "720p.WEB-DL.H.264.DUAL-Grupo",
        )
        self.assertEqual(name, "Serie.S01E01.720p.WEB-DL.H.264.DUAL-Grupo.mkv")

    def test_build_name_removes_empty_and_illegal(self):
        ep = Episode(self.folder / "x.mkv", 100, 1, 1)
        name = build_name(ep, "Serie: Teste?", 1, "{series}.S{season:02d}E{episode:02d}{tags}", "")
        self.assertEqual(name, "Serie Teste.S01E01.mkv")

    def test_plan_and_apply(self):
        scan = scan_folder(self.folder)
        plan = plan_renames(scan, tags="720p.WEB-DL.H.264")
        self.assertEqual([p.status for p in plan.pairs], ["ok", "ok", "ok"])
        results = apply_plan(plan)
        self.assertEqual({r["status"] for r in results}, {"ok"})
        names = sorted(p.name for p in self.folder.glob("*.mkv"))
        self.assertEqual(
            names,
            [f"Serie.S01E0{i}.720p.WEB-DL.H.264.mkv" for i in (1, 2, 3)],
        )

    def test_idempotent_second_plan(self):
        scan = scan_folder(self.folder)
        apply_plan(plan_renames(scan, tags="720p.WEB-DL.H.264"))
        scan2 = scan_folder(self.folder)
        plan2 = plan_renames(scan2, tags="720p.WEB-DL.H.264")
        self.assertEqual(plan2.actionable, [])

    def test_conflict_with_existing_file(self):
        scan = scan_folder(self.folder)
        target = self.folder / "Serie.S01E01.720p.mkv"
        touch(target, 5)
        # ep 1 original é serie.s01e01.mkv; alvo existe -> conflito
        plan = plan_renames(scan, tags="720p")
        statuses = {p.old.name: p.status for p in plan.pairs}
        self.assertEqual(statuses["serie.s01e01.mkv"], "conflict")
        results = apply_plan(plan)
        self.assertNotIn(str(target), [r["new"] for r in results])
        self.assertEqual(target.stat().st_size, 5)  # não sobrescrito

    def test_same_name_is_noop(self):
        (self.folder / "serie.s01e02.mkv").rename(self.folder / "Serie.S01E02.mkv")
        scan = scan_folder(self.folder)
        plan = plan_renames(scan, tags="")
        statuses = {p.old.name: p.status for p in plan.pairs}
        self.assertEqual(statuses["Serie.S01E02.mkv"], "same")

    def test_missing_series_errors(self):
        scan = scan_folder(self.folder)
        scan.series = None
        plan = plan_renames(scan, tags="")
        self.assertEqual(len(plan.errors), 3)
        self.assertIn("série", plan.errors[0].lower())


class TestFolderRename(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.folder = self.root / "Serie.S02.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup"
        self.folder.mkdir()
        touch(self.folder / "Serie.S02E01.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup.mkv", 100)

    def tearDown(self):
        self.tmp.cleanup()

    def test_plan_and_apply_folder_rename(self):
        pair = plan_folder_rename(
            self.folder, series="Serie", season=3,
            tags="720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup",
        )
        self.assertEqual(pair.status, "ok")
        self.assertEqual(pair.new.name, "Serie.S03.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup")
        result = apply_folder_rename(pair)
        self.assertEqual(result["status"], "ok")
        self.assertTrue(pair.new.is_dir())
        self.assertFalse(self.folder.exists())
        self.assertTrue((pair.new / "Serie.S02E01.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup.mkv").is_file())

    def test_folder_same_and_conflict(self):
        same = plan_folder_rename(self.folder, series="Serie", season=2,
                                  tags="720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup")
        self.assertEqual(same.status, "same")
        (self.root / "Serie.S03.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup").mkdir()
        conflict = plan_folder_rename(self.folder, series="Serie", season=3,
                                      tags="720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup")
        self.assertEqual(conflict.status, "conflict")

    def test_folder_invalid_series_or_season(self):
        self.assertEqual(plan_folder_rename(self.folder, series="", season=3).status, "error")
        self.assertEqual(plan_folder_rename(self.folder, series="Serie", season=None).status, "error")


class TestDatabase(unittest.TestCase):
    def test_history_roundtrip(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = Database(Path(tmp) / "h.db")
            entry_id = db.add_history(
                "rename", "ok", series="Serie", season=1, folder="/tmp",
                episode_count=3, details={"renamed": 3}, errors=["aviso"],
            )
            rows = db.list_history()
            self.assertEqual(rows[0]["id"], entry_id)
            self.assertEqual(rows[0]["series"], "Serie")
            self.assertIn('"renamed": 3', rows[0]["details"])
            self.assertEqual(db.get_history(entry_id)["episode_count"], 3)
            db.clear_history()
            self.assertEqual(db.list_history(), [])


class TestValidators(unittest.TestCase):
    def test_lang(self):
        self.assertTrue(is_portuguese("por"))
        self.assertTrue(is_portuguese("pob"))
        self.assertTrue(is_portuguese("pt-BR"))
        self.assertTrue(is_english("eng"))
        self.assertTrue(is_english("en-US"))
        self.assertFalse(is_portuguese("eng"))
        self.assertFalse(is_english(None))

    def test_filename(self):
        ok, cleaned = validate_filename('Serie: A/B*?')
        self.assertTrue(ok)
        self.assertEqual(cleaned, "Serie AB")
        self.assertFalse(validate_filename("   ")[0])

    def test_tracker_url(self):
        self.assertTrue(validate_tracker_url("https://tracker.example/announce")[0])
        self.assertFalse(validate_tracker_url("tracker.example")[0])
        self.assertFalse(validate_tracker_url("")[0])

    def test_piece_length(self):
        self.assertTrue(validate_piece_length(4 * 1024 * 1024))
        self.assertFalse(validate_piece_length(3 * 1024 * 1024))
        self.assertFalse(validate_piece_length(1024))


if __name__ == "__main__":
    unittest.main(verbosity=2)
