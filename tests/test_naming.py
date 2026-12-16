"""Testes do módulo de padrões de nomenclatura."""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.naming import (  # noqa: E402
    PRESETS,
    infer_pattern,
    parse_example,
    render_folder_name,
    resolve_example_season,
    preset_template,
    preview_example,
    render_name,
)


class TestInferPattern(unittest.TestCase):
    def test_user_example_roundtrip(self):
        example = "Serie.S01E07.1080p.WEB-DL.H.264.DUAL-Grupo.mp4"
        template, tags = infer_pattern(example)
        self.assertEqual(template, "{series}.S{season:02d}E{episode:02d}{tags}")
        self.assertEqual(tags, "1080p.WEB-DL.H.264.DUAL-Grupo")
        rebuilt = preview_example(template, tags, series="Serie", season=1, episode=7,
                                  extension=".mp4")
        self.assertEqual(rebuilt, example)

    def test_other_separator(self):
        template, tags = infer_pattern("Minha Serie - S03E12 - 720p.BluRay.x264.mkv")
        self.assertEqual(template, "{series} - S{season:02d}E{episode:02d}{tags}")
        self.assertEqual(tags, " - 720p.BluRay.x264")
        self.assertEqual(
            preview_example(template, tags, series="Minha Serie", season=3, episode=12),
            "Minha Serie - S03E12 - 720p.BluRay.x264.mkv",
        )

    def test_nxnn_example(self):
        template, tags = infer_pattern("Serie.01x05.1080p.WEB-DL.H.264.mkv")
        self.assertEqual(template, "{series}.{season:02d}x{episode:02d}{tags}")
        self.assertEqual(tags, "1080p.WEB-DL.H.264")

    def test_example_without_tags(self):
        template, tags = infer_pattern("Serie.S01E02.mkv")
        self.assertEqual(template, "{series}.S{season:02d}E{episode:02d}{tags}")
        self.assertEqual(tags, "")

    def test_example_without_extension_keeps_full_tags(self):
        example = "Serie.S03E17.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup"
        template, tags = infer_pattern(example)
        self.assertEqual(template, "{series}.S{season:02d}E{episode:02d}{tags}")
        self.assertEqual(tags, "720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup")

    def test_parse_example_extracts_series_season_and_tags(self):
        pattern = parse_example("Serie.S03E17.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup")
        self.assertEqual(pattern.series, "Serie")
        self.assertEqual(pattern.season, 3)
        self.assertEqual(pattern.episode, 17)
        self.assertEqual(pattern.tags, "720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup")
        self.assertEqual(pattern.template, "{series}.S{season:02d}E{episode:02d}{tags}")
        self.assertEqual(
            preview_example(pattern.template, pattern.tags, series=pattern.series,
                            season=pattern.season, episode=18),
            "Serie.S03E18.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup.mkv",
        )

    def test_folder_example_without_episode(self):
        example = "Serie.S03.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup"
        template, tags = infer_pattern(example)
        self.assertEqual(template, "{series}.S{season:02d}E{episode:02d}{tags}")
        self.assertEqual(tags, "720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup")
        pattern = parse_example(example)
        self.assertEqual(pattern.series, "Serie")
        self.assertEqual(pattern.season, 3)
        self.assertIsNone(pattern.episode)
        self.assertEqual(pattern.tags, "720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup")
        self.assertEqual(
            preview_example(pattern.template, pattern.tags, series=pattern.series,
                            season=pattern.season, episode=17),
            "Serie.S03E17.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup.mkv",
        )

    def test_parse_example_with_spaces_and_extension(self):
        pattern = parse_example("Minha Serie - S03E12 - 720p.BluRay.x264.mkv")
        self.assertEqual(pattern.series, "Minha Serie")
        self.assertEqual((pattern.season, pattern.episode), (3, 12))
        self.assertEqual(pattern.tags, " - 720p.BluRay.x264")
        self.assertEqual(pattern.extension, ".mkv")

    def test_example_season_does_not_override_scanned_season(self):
        # Pasta 's08' (temporada 8) + exemplo de release da S07: mantém a S08.
        pattern = parse_example("NCIS.S07.720p.AMZN.WEB-DL.DDP2.0.H.264.DUAL-NoGroup")
        self.assertEqual(pattern.season, 7)
        self.assertEqual(resolve_example_season(pattern, 8), 8)
        self.assertEqual(resolve_example_season(pattern, None), 7)
        self.assertEqual(
            render_folder_name(series="NCIS",
                               season=resolve_example_season(pattern, 8),
                               tags=pattern.tags),
            "NCIS.S08.720p.AMZN.WEB-DL.DDP2.0.H.264.DUAL-NoGroup",
        )

    def test_invalid_example(self):
        for bad in ("", "   ", "sem-numero-de-episodio.mkv"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    infer_pattern(bad)


class TestPresetsAndRender(unittest.TestCase):
    def test_presets_valid(self):
        for name, template in PRESETS:
            with self.subTest(preset=name):
                out = preview_example(template, "1080p.WEB-DL.H.264", series="Serie", season=1,
                                      episode=2)
                self.assertTrue(out.startswith("Serie"))
                self.assertTrue(out.endswith(".mkv"))
                self.assertNotIn("..", out)
                self.assertNotIn("{", out)

    def test_preset_lookup(self):
        self.assertEqual(preset_template(PRESETS[0][0]), PRESETS[0][1])
        self.assertEqual(preset_template("desconhecido"), PRESETS[0][1])

    def test_render_validations(self):
        with self.assertRaises(ValueError):
            render_name(series="Serie", season=1, episode=None)
        with self.assertRaises(ValueError):
            render_name(series="", season=1, episode=1)
        with self.assertRaises(ValueError):
            render_name(series="Serie", season=None, episode=1)
        with self.assertRaises(ValueError):
            render_name(series="Serie", season=1, episode=1, template="{inexistente}")

    def test_folder_name_from_series_season_tags(self):
        name = render_folder_name(
            series="Serie", season=3,
            tags="720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup",
        )
        self.assertEqual(name, "Serie.S03.720p.WEB-DL.DDP2.0.H.264.DUAL-NoGroup")
        self.assertEqual(render_folder_name(series="Serie", season=3, tags=""),
                         "Serie.S03")
        with self.assertRaises(ValueError):
            render_folder_name(series="", season=3)
        with self.assertRaises(ValueError):
            render_folder_name(series="Serie", season=None)

    def test_defaults_media_type_and_folder_template(self):
        import json
        data = json.loads((PROJECT_ROOT / "config" / "defaults.json").read_text(encoding="utf-8"))
        self.assertEqual(data["media_type"], "series")
        self.assertEqual(data["folder_template"], "{series}.S{season:02d}{tags}")

    def test_title_placeholder_dropped_when_empty(self):
        out = render_name(series="Serie", season=1, episode=3,
                          template="{series}.S{season:02d}E{episode:02d}.{title}{tags}",
                          tags="720p", title="")
        self.assertEqual(out, "Serie.S01E03.720p.mkv")


if __name__ == "__main__":
    unittest.main(verbosity=2)
