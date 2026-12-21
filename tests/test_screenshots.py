"""Testes de geração de screenshots com FFmpeg real."""
from __future__ import annotations

import random
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core.screenshot_generator import (  # noqa: E402
    FrameSample,
    allocate_shots,
    analyze_window,
    choose_best_frame,
    detect_interlaced,
    ensure_outside_media,
    format_time_text,
    frame_brightness,
    parse_frame_metrics,
    generate_for_movie,
    generate_for_season,
    generate_screenshots,
    name_prefix_for,
    output_dir_for,
    parse_time_text,
    plan_shot_episodes,
    resolve_screenshots_root,
    stratified_positions,
)

HAVE_FFMPEG = bool(shutil.which("ffmpeg") and shutil.which("ffprobe"))


def make_video(dest: Path, duration: float = 1.0, source: str = "testsrc") -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
           "-f", "lavfi", "-i", f"{source}=duration={duration}:size=160x120:rate=5"]
    if source == "testsrc":
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    else:
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p"]
    cmd.append(str(dest))
    subprocess.run(cmd, check=True, capture_output=True)
    return dest


class TestSelection(unittest.TestCase):
    def test_allocate_more_episodes_than_shots(self):
        files = [Path(f"e{i}.mkv") for i in range(8)]
        alloc = allocate_shots(files, 6, random.Random(1))
        self.assertEqual(sum(n for _, n in alloc), 6)
        self.assertEqual(len({f for f, _ in alloc}), 6)  # episódios diferentes

    def test_allocate_fewer_episodes_than_shots(self):
        files = [Path(f"e{i}.mkv") for i in range(2)]
        alloc = allocate_shots(files, 6, random.Random(1))
        self.assertEqual(sum(n for _, n in alloc), 6)
        self.assertEqual({f for f, _ in alloc}, set(files))
        self.assertEqual(sorted(n for _, n in alloc), [3, 3])

    def test_stratified_positions_spread(self):
        times = stratified_positions(6, 100.0, random.Random(7))
        self.assertEqual(len(times), 6)
        self.assertEqual(times, sorted(times))
        self.assertGreaterEqual(min(times), 9.9)
        self.assertLessEqual(max(times), 90.0)
        gaps = [b - a for a, b in zip(times, times[1:])]
        self.assertTrue(all(g > 1 for g in gaps))

    def test_plan_shot_episodes_keeps_count_and_choices(self):
        files = [Path(f"e{i}.mkv") for i in range(8)]
        picks = plan_shot_episodes(files, 6, random.Random(1))
        self.assertEqual(len(picks), 6)
        self.assertEqual(len(set(picks)), 6)  # um episódio por imagem
        few = plan_shot_episodes(files[:2], 5, random.Random(1))
        self.assertEqual(len(few), 5)
        self.assertEqual(set(few), set(files[:2]))

    def test_parse_frame_metrics(self):
        text = """frame:0    pts:0       pts_time:0
lavfi.blur=4.5
lavfi.signalstats.YAVG=120.5
lavfi.scene_score=0.000000
frame:1    pts:1       pts_time:0.2
lavfi.blur=2.0
lavfi.signalstats.YAVG=80.0
lavfi.scene_score=0.500000
"""
        samples = parse_frame_metrics(text, window_start=1.0)
        self.assertEqual(len(samples), 2)
        self.assertAlmostEqual(samples[0].time, 1.0)
        self.assertAlmostEqual(samples[0].blur, 4.5)
        self.assertAlmostEqual(samples[0].brightness, 120.5)
        self.assertAlmostEqual(samples[1].time, 1.2)
        self.assertAlmostEqual(samples[1].scene, 0.5)

    def test_choose_best_frame_prefers_sharp_bright_without_scene_cut(self):
        samples = [
            FrameSample(time=9.5, blur=1.0, brightness=120.0, scene=0.8),  # corte
            FrameSample(time=9.8, blur=1.0, brightness=5.0, scene=0.0),    # escuro
            FrameSample(time=10.0, blur=6.0, brightness=120.0, scene=0.0),
            FrameSample(time=10.6, blur=2.0, brightness=120.0, scene=0.0),
        ]
        best = choose_best_frame(samples, 10.0, avoid_black=True, black_threshold=32.0)
        self.assertIsNotNone(best)
        self.assertAlmostEqual(best.time, 10.6)

    def test_choose_best_frame_keeps_near_when_blur_is_similar(self):
        samples = [
            FrameSample(time=9.3, blur=4.0, brightness=120.0, scene=0.0),
            FrameSample(time=10.0, blur=4.2, brightness=120.0, scene=0.0),
            FrameSample(time=10.7, blur=4.1, brightness=120.0, scene=0.0),
        ]
        best = choose_best_frame(samples, 10.0)
        self.assertAlmostEqual(best.time, 10.0)

    def test_time_text_roundtrip_and_validation(self):
        self.assertEqual(format_time_text(0), "00:00")
        self.assertEqual(format_time_text(125.4), "02:05")
        self.assertAlmostEqual(parse_time_text("02:05"), 125.0)
        self.assertAlmostEqual(parse_time_text("12.5"), 750.0)
        self.assertAlmostEqual(parse_time_text("1:00:00"), 3600.0)
        with self.assertRaises(ValueError):
            parse_time_text("abc")
        with self.assertRaises(ValueError):
            parse_time_text("-1:00")
        with self.assertRaises(ValueError):
            parse_time_text("10:00", duration=60.0)

    def test_paths_and_prefix(self):
        root = Path("/tmp/shots")
        self.assertEqual(output_dir_for(root, series="Minha Serie", season=1),
                         root / "Minha Serie" / "S01")
        self.assertEqual(output_dir_for(root, movie="Meu Filme"), root / "Meu Filme")
        self.assertEqual(name_prefix_for(series="Minha Serie", season=1), "Minha.Serie.S01")
        self.assertEqual(name_prefix_for(movie="Meu Filme"), "Meu.Filme")

    def test_outside_media_rule(self):
        media = Path("/tmp/media/Serie S01")
        ensure_outside_media(Path("/tmp/shots"), media)  # não lança
        with self.assertRaises(ValueError):
            ensure_outside_media(media, media)
        with self.assertRaises(ValueError):
            ensure_outside_media(media / "screenshots", media)

    def test_resolve_root_relative(self):
        root = resolve_screenshots_root("screenshots_teste")
        self.assertTrue(root.is_absolute())
        self.assertTrue(root.name == "screenshots_teste")

    def test_resolve_root_relative_to_base_dir(self):
        base = Path("/tmp/Series/Serie")
        self.assertEqual(resolve_screenshots_root("screenshots", base_dir=base),
                         (base / "screenshots").resolve())
        self.assertEqual(resolve_screenshots_root("", base_dir=base),
                         (base / "screenshots").resolve())
        self.assertEqual(resolve_screenshots_root("/tmp/abs/shots", base_dir=base),
                         Path("/tmp/abs/shots").resolve())


@unittest.skipUnless(HAVE_FFMPEG, "ffmpeg/ffprobe indisponíveis")
class TestGeneration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.media = self.base / "Serie S01"
        self.shots = self.base / "screenshots"
        self.media.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _make_season(self, n: int, duration: float = 1.5) -> list[Path]:
        return [make_video(self.media / f"serie.s01e{i:02d}.mkv", duration)
                for i in range(1, n + 1)]

    def test_series_six_shots_across_episodes_outside_media(self):
        episodes = self._make_season(8)
        before = {p.name for p in self.media.iterdir()}

        results = generate_for_season(
            episodes, self.media, series="Serie", season=1, root=self.shots, seed=42,
        )
        self.assertEqual(len(results), 6)
        self.assertTrue(all(r.status == "ok" for r in results), [r.message for r in results])

        out_dir = self.shots / "Serie" / "S01"
        files = sorted(out_dir.glob("*.jpg"))
        self.assertEqual([f.name for f in files], [f"Serie.S01-{i:02d}.jpg" for i in range(1, 7)])

        # distribuídos entre episódios diferentes e dentro do intervalo 10%–90%
        sources = {r.source for r in results}
        self.assertEqual(len(sources), 6)
        for r in results:
            self.assertGreaterEqual(r.timestamp, 1.5 * 0.10 - 0.01)
            self.assertLessEqual(r.timestamp, 1.5 * 0.90 + 0.01)

        # nada foi criado dentro da pasta da série
        self.assertEqual({p.name for p in self.media.iterdir()}, before)
        self.assertEqual(list(self.media.glob("*.jpg")), [])

    def test_movie_six_shots(self):
        movie_dir = self.base / "Filmes"
        movie = make_video(movie_dir / "Meu.Filme.2005.1080p.mkv", 2.0)
        results = generate_for_movie(movie, title="Meu Filme", root=self.shots, seed=7)
        self.assertEqual(len(results), 6)
        self.assertTrue(all(r.status == "ok" for r in results), [r.message for r in results])
        files = sorted((self.shots / "Meu Filme").glob("Meu.Filme-*.jpg"))
        self.assertEqual(len(files), 6)
        self.assertEqual(list(movie_dir.glob("*.jpg")), [])  # nada na pasta do filme

    def test_refuses_output_inside_media_folder(self):
        episodes = self._make_season(2)
        with self.assertRaises(ValueError):
            generate_for_season(episodes, self.media, series="Serie", season=1,
                                root=self.media / "screenshots", seed=1)
        self.assertFalse((self.media / "screenshots").exists())

    def test_positions_between_10_and_90_percent_for_movie(self):
        movie_dir = self.base / "Filmes"
        movie = make_video(movie_dir / "Filme.1080p.mkv", 4.0)
        results = generate_for_movie(movie, title="Filme", root=self.shots, seed=99, count=6)
        self.assertEqual(len(results), 6)
        self.assertTrue(all(r.status == "ok" for r in results), [r.message for r in results])
        self.assertEqual(len({round(r.timestamp, 2) for r in results}), 6)
        for r in results:
            self.assertGreaterEqual(r.timestamp, 4.0 * 0.10 - 0.01)
            self.assertLessEqual(r.timestamp, 4.0 * 0.90 + 0.01)

    def test_positions_between_10_and_90_percent_for_series(self):
        episodes = self._make_season(8, duration=4.0)
        results = generate_for_season(episodes, self.media, series="Serie", season=3,
                                      root=self.shots, seed=21, count=6)
        self.assertEqual(len(results), 6)
        for r in results:
            self.assertGreaterEqual(r.timestamp, 4.0 * 0.10 - 0.01)
            self.assertLessEqual(r.timestamp, 4.0 * 0.90 + 0.01)

    def test_invalid_media_root_is_media(self):
        episodes = self._make_season(2)
        with self.assertRaises(ValueError):
            generate_for_season(episodes, self.media, series="Serie", season=1,
                                root=self.media, seed=1)

    def test_images_are_valid_jpeg(self):
        episodes = self._make_season(3)
        results = generate_for_season(episodes, self.media, series="Serie", season=2,
                                      root=self.shots, seed=3, width=120, quality=80)
        self.assertTrue(all(r.status == "ok" for r in results), [r.message for r in results])
        for r in results:
            self.assertTrue(r.path.read_bytes().startswith(b"\xff\xd8"))  # cabeçalho JPEG
            self.assertFalse(r.path.with_name(r.path.stem + ".part.jpg").exists())
            dims = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=width,height", "-of", "csv=p=0", str(r.path)],
                capture_output=True, text=True).stdout.strip().split(",")
            self.assertLessEqual(int(dims[0]), 120)

    def test_default_width_keeps_video_resolution(self):
        from core.screenshot_generator import _jpeg_quality, _video_filter

        self.assertEqual(_jpeg_quality(100), 1)   # máxima qualidade, sem compressão extra
        self.assertEqual(_jpeg_quality(1), 31)
        self.assertEqual(_video_filter(0), "setsar=1")  # sem escala
        self.assertIn("scale=", _video_filter(1280))
        episodes = self._make_season(2)  # vídeos de teste: 160x120
        out = self.shots / "native"
        results = generate_screenshots(episodes, out, count=2, seed=4, name_prefix="N")
        self.assertTrue(all(r.status == "ok" for r in results), [r.message for r in results])
        for r in results:
            dims = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries", "stream=width,height", "-of", "csv=p=0", str(r.path)],
                capture_output=True, text=True).stdout.strip().split(",")
            self.assertEqual((int(dims[0]), int(dims[1])), (160, 120))

    def test_analyze_window_returns_metrics(self):
        movie = make_video(self.base / "metrics.mkv", 2.0)
        samples = analyze_window(movie, 1.0, 2.0, ffmpeg="ffmpeg")
        self.assertGreaterEqual(len(samples), 2)
        self.assertTrue(all(s.blur is not None for s in samples))
        self.assertTrue(all(s.brightness is not None for s in samples))

    def test_detect_interlaced_and_extract_deinterlaced(self):
        progressive = make_video(self.base / "progressive.mp4", 2.0)
        self.assertFalse(detect_interlaced(progressive, 2.0, ffmpeg="ffmpeg"))
        interlaced = self.base / "interlaced.mp4"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-i", str(progressive),
            "-vf", "tinterlace=interleave_top,fieldorder=tff",
            "-flags", "+ilme+ildct", "-c:v", "libx264", "-preset", "ultrafast",
            "-pix_fmt", "yuv420p", str(interlaced),
        ], check=True, capture_output=True)
        self.assertTrue(detect_interlaced(interlaced, 2.0, ffmpeg="ffmpeg"))
        out = self.shots / "interlaced"
        results = generate_screenshots([interlaced], out, count=2, seed=3, name_prefix="I")
        self.assertTrue(all(r.status == "ok" for r in results), [r.message for r in results])

    def test_avoids_black_frames(self):
        # vídeo com 1a metade preta e 2a metade colorida
        mixed = self.base / "mixed.mkv"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=160x120:d=1.0:r=5",
            "-f", "lavfi", "-i", "testsrc=duration=1.0:size=160x120:rate=5",
            "-filter_complex", "[0:v][1:v]concat=n=2:v=1:a=0[v]", "-map", "[v]",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(mixed),
        ], check=True, capture_output=True)

        black = self.base / "black.mkv"
        subprocess.run([
            "ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
            "-f", "lavfi", "-i", "color=c=black:s=160x120:d=1.0:r=5",
            "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(black),
        ], check=True, capture_output=True)
        self.assertIsNotNone(frame_brightness(black))

        out = self.shots / "avoid"
        results = generate_screenshots([mixed], out, count=4, seed=11, name_prefix="mix",
                                       avoid_black=True, max_attempts=6, black_threshold=32.0)
        ok = [r for r in results if r.status == "ok"]
        self.assertEqual(len(ok), 4)
        self.assertGreaterEqual(sum(1 for r in ok if (r.brightness or 0) >= 32.0), 2)

    def test_shot_plan_with_explicit_and_random_times(self):
        episodes = self._make_season(2, duration=4.0)
        out = self.shots / "plan"
        plan = [
            (episodes[1], 1.0),          # tempo explícito (editado)
            (episodes[0], None),         # tempo sorteado dentro do intervalo
        ]
        results = generate_screenshots(episodes, out, count=2, seed=5, name_prefix="P",
                                       shot_plan=plan, range_start=0.25, range_end=0.75)
        self.assertEqual(len(results), 2)
        self.assertTrue(all(r.status == "ok" for r in results), [r.message for r in results])
        self.assertEqual(results[0].source, episodes[1])
        self.assertLessEqual(abs(results[0].timestamp - 1.0), 1.0)
        self.assertEqual(results[1].source, episodes[0])
        self.assertGreaterEqual(results[1].timestamp, 4.0 * 0.25 - 0.05)
        self.assertLessEqual(results[1].timestamp, 4.0 * 0.75 + 0.05)

    def test_custom_range_for_movie_positions(self):
        movie_dir = self.base / "Filmes"
        movie = make_video(movie_dir / "Filme.1080p.mkv", 10.0)
        results = generate_for_movie(movie, title="Filme", root=self.shots, seed=3,
                                     count=4, range_start=0.30, range_end=0.60)
        self.assertEqual(len(results), 4)
        self.assertTrue(all(r.status == "ok" for r in results), [r.message for r in results])
        for r in results:
            self.assertGreaterEqual(r.timestamp, 10.0 * 0.30 - 0.1)
            self.assertLessEqual(r.timestamp, 10.0 * 0.60 + 0.1)

    def test_cancel(self):
        import threading
        episodes = self._make_season(3)
        cancel = threading.Event()
        cancel.set()
        results = generate_for_season(episodes, self.media, series="Serie", season=1,
                                      root=self.shots, seed=5, cancel=cancel)
        self.assertTrue(all(r.status == "cancelled" for r in results))

    def test_regenerate_removes_stale_files(self):
        episodes = self._make_season(3)
        out = self.shots / "regen"
        generate_screenshots(episodes[:1], out, count=6, seed=1, name_prefix="X")
        self.assertEqual(len(list(out.glob("X-*.jpg"))), 6)
        generate_screenshots(episodes[:1], out, count=3, seed=2, name_prefix="X")
        self.assertEqual(len(list(out.glob("X-*.jpg"))), 3)

    def test_progress_callback(self):
        episodes = self._make_season(2)
        events: list[tuple[int, int]] = []
        generate_screenshots(episodes, self.shots / "prog", count=6, seed=1, name_prefix="P",
                             on_progress=lambda d, t, msg: events.append((d, t)))
        self.assertEqual(events[-1], (6, 6))
        self.assertEqual([d for d, _ in events], [1, 2, 3, 4, 5, 6])


if __name__ == "__main__":
    unittest.main(verbosity=2)
