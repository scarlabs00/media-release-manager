"""Testes de criação/conferência de torrents (inclui paridade com mktorrent)."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from core import bencode  # noqa: E402
from core.torrent_creator import (  # noqa: E402
    collect_files,
    create_torrent,
    mask_announce,
    read_torrent,
    validate_target,
    verify_torrent,
)

TRACKER = "https://tracker.example/announce.php"
TORRENT_NAME = "Serie.S01.720p.WEB-DL.H.264.DUAL-Grupo"


class TestBencode(unittest.TestCase):
    def test_roundtrip(self):
        data = {"announce": TRACKER, "info": {"name": "x", "piece length": 262144,
                                              "pieces": b"\x01\x02", "private": 1,
                                              "files": [{"length": 10, "path": ["a", "b.mkv"]}]}}
        encoded = bencode.encode(data)
        decoded = bencode.decode(encoded)
        self.assertEqual(decoded[b"announce"].decode(), TRACKER)
        self.assertEqual(bencode.encode(decoded), encoded)
        info = decoded[b"info"]
        self.assertEqual(info[b"name"], b"x")
        self.assertLess(encoded.index(b"files"), encoded.index(b"name"))  # chaves ordenadas

    def test_invalid_data(self):
        with self.assertRaises(ValueError):
            bencode.decode(b"i123")
        with self.assertRaises(ValueError):
            bencode.decode(b"d3:abc")


class TestAnnounce(unittest.TestCase):
    def test_mask(self):
        masked = mask_announce(f"{TRACKER}?passkey=supersecreto")
        self.assertNotIn("supersecreto", masked)
        self.assertIn("***", masked)
        self.assertNotIn("supersecreto", mask_announce("https://t/announce?key=supersecreto"))


class TestTorrentCreation(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / "Serie"
        self.target = self.base / TORRENT_NAME
        self.target.mkdir(parents=True)
        (self.target / "Serie.S01E01.mkv").write_bytes(os.urandom(300_000))
        (self.target / "Serie.S01E02.mkv").write_bytes(os.urandom(200_000))
        # auxiliares que NÃO devem entrar por padrão
        (self.target / "screenshots").mkdir()
        (self.target / "screenshots" / "Serie.S01-01.jpg").write_bytes(b"jpg")
        (self.target / "Torrents").mkdir()
        (self.target / "Torrents" / "velho.torrent").write_bytes(b"tor")

    def tearDown(self):
        self.tmp.cleanup()

    def _create(self, **kwargs):
        params = dict(announce=TRACKER, name=TORRENT_NAME, parent_dir=self.base,
                      piece_length=1 << 18, creation_date=1700000000)
        params.update(kwargs)
        return create_torrent(self.target, **params)

    def test_default_output_layout_and_metadata(self):
        result = self._create()
        self.assertEqual(result.status, "ok", result.message)
        expected = self.base / "Torrents" / f"{TORRENT_NAME}.torrent"
        self.assertEqual(result.torrent_path, expected)
        self.assertTrue(expected.is_file())
        self.assertTrue(result.private)
        self.assertEqual(result.piece_length, 1 << 18)
        self.assertEqual(result.file_count, 2)  # screenshots/Torrents excluídos
        self.assertEqual(result.total_size, 500_000)
        self.assertEqual(result.piece_count, -(-500_000 // (1 << 18)))

        meta = read_torrent(expected)
        self.assertEqual(meta["name"], TORRENT_NAME)
        self.assertEqual(meta["announce"], TRACKER)
        self.assertTrue(meta["private"])
        self.assertEqual(meta["piece_length"], 1 << 18)
        self.assertTrue(meta["pieces_valid"])
        self.assertEqual(meta["piece_count"], meta["expected_piece_count"])
        paths = {f["path"] for f in meta["files"]}
        self.assertEqual(paths, {"Serie.S01E01.mkv", "Serie.S01E02.mkv"})
        self.assertEqual(meta["info_hash"], result.info_hash)

    def test_only_video_episodes_in_folder_by_default(self):
        (self.target / "Serie.S01E01.nfo").write_bytes(b"nfo")
        (self.target / "poster.jpg").write_bytes(b"jpg")
        files = collect_files(self.target)
        self.assertEqual(sorted(f.name for f in files),
                         ["Serie.S01E01.mkv", "Serie.S01E02.mkv"])

    def test_movie_single_file_without_folder(self):
        movie = self.base / "Filme.2020.1080p.mkv"
        movie.write_bytes(os.urandom(1000))
        self.assertEqual(collect_files(movie), [movie])
        result = create_torrent(
            movie, announce=TRACKER, name="Filme.2020.1080p",
            output=self.base / "Torrents" / "Filme.2020.1080p.torrent",
            piece_length=1 << 16, creation_date=1700000000, backend="builtin",
        )
        self.assertEqual(result.status, "ok", result.message)
        self.assertEqual(result.file_count, 1)
        meta = read_torrent(result.torrent_path)
        self.assertEqual(meta["name"], "Filme.2020.1080p")
        self.assertEqual(meta["file_count"], 1)
        self.assertEqual(meta["files"], [])  # torrent de arquivo único (sem pasta)

    def test_verify_ok(self):
        result = self._create()
        ok, problems, meta = verify_torrent(result.torrent_path)
        self.assertTrue(ok, problems)
        self.assertEqual(meta["info_hash"], result.info_hash)

    def test_include_aux_when_explicit(self):
        result = self._create(include_aux=True)
        self.assertEqual(result.status, "ok", result.message)
        self.assertEqual(result.file_count, 4)

    def test_passkey_in_announce_but_masked_in_result(self):
        result = self._create(announce=f"{TRACKER}?passkey=SEGREDO123")
        meta = read_torrent(result.torrent_path)
        raw = bencode.decode(result.torrent_path.read_bytes())
        self.assertIn(b"SEGREDO123", raw[b"announce"])  # está no torrent
        self.assertNotIn("SEGREDO123", result.announce)  # mas não no relatório
        self.assertNotIn("SEGREDO123", meta["announce"])
        self.assertIn("***", result.announce)

    def test_refuses_overwrite_existing(self):
        result = self._create()
        sentinel = result.torrent_path.read_bytes()
        second = self._create(creation_date=1700000001)
        self.assertEqual(second.status, "error")
        self.assertIn("já existe", second.message)
        self.assertEqual(result.torrent_path.read_bytes(), sentinel)
        third = self._create(overwrite=True, creation_date=1700000002)
        self.assertEqual(third.status, "ok")

    def test_validations(self):
        self.assertEqual(self._create(announce="tracker-sem-esquema").status, "error")
        self.assertEqual(self._create(piece_length=12345).status, "error")
        missing = create_torrent(self.base / "nao-existe", announce=TRACKER)
        self.assertEqual(missing.status, "error")
        empty_dir = self.base / "vazia"
        empty_dir.mkdir()
        self.assertEqual(create_torrent(empty_dir, announce=TRACKER).status, "error")

    def test_validate_target_and_collect_files(self):
        self.assertEqual(validate_target(self.target), [])
        names = [p.name for p in collect_files(self.target)]
        self.assertEqual(names, ["Serie.S01E01.mkv", "Serie.S01E02.mkv"])
        self.assertEqual(len(collect_files(self.target, include_aux=True)), 4)

    def test_name_override(self):
        result = self._create(name="Outro.Nome.S01")
        self.assertEqual(result.status, "ok", result.message)
        self.assertEqual(result.torrent_path.name, "Outro.Nome.S01.torrent")
        self.assertEqual(read_torrent(result.torrent_path)["name"], "Outro.Nome.S01")


def _fake_libtorrent(version: str = "2.1"):
    """Módulo libtorrent falso para testar as duas APIs sem o binário real."""
    module = types.ModuleType("libtorrent")
    module.__version__ = version

    def build_entry(ct):
        names = [f.filename.replace("\\", "/") for f in ct.files]
        multifile = len(names) > 1 or "/" in names[0]
        root = names[0].split("/")[0] if multifile else names[0]
        total = sum(f.size for f in ct.files)
        count = (total + ct.piece_size - 1) // ct.piece_size if total else 0
        info = {
            b"name": root.encode(),
            b"piece length": ct.piece_size,
            b"pieces": b"\xaa" * (20 * count),
        }
        if ct.private:
            info[b"private"] = 1
        if multifile:
            info[b"files"] = [
                {
                    b"length": f.size,
                    b"path": [p.encode() for p in f.filename.replace("\\", "/").split("/")[1:]],
                }
                for f in ct.files
            ]
        else:
            info[b"length"] = ct.files[0].size
        entry = {b"info": info}
        if ct.trackers:
            entry[b"announce"] = ct.trackers[0].encode()
        if ct.comment:
            entry[b"comment"] = ct.comment.encode()
        if ct.creator:
            entry[b"created by"] = ct.creator.encode()
        if ct.creation_date is not None:
            entry[b"creation date"] = int(ct.creation_date)
        return entry

    class FakeFileEntry:
        def __init__(self, filename, size, flags=0, mtime=0, symlink=""):
            self.filename = filename
            self.size = size

    class FakeCreateTorrent:
        v1_only = 1 << 2

        def __init__(self, files, piece_size=0, flags=0):
            self.files = list(files)
            self.piece_size = piece_size
            self.flags = flags
            self.trackers = []
            self.comment = ""
            self.creator = ""
            self.private = False
            self.creation_date = None

        def set_priv(self, value):
            self.private = bool(value)

        def add_tracker(self, url, tier=0):
            self.trackers.append(url)

        def set_comment(self, value):
            self.comment = value

        def set_creator(self, value):
            self.creator = value

        def set_creation_date(self, value):
            self.creation_date = value

        def generate(self):
            if getattr(self, "break_generate", False):
                return {b"sem-info": 1}
            return build_entry(self)

    created: list = []

    def set_piece_hashes(ct, path):
        ct.hashed_from = path

    def create_torrent_21(files, piece_size=0, flags=0):
        ct = FakeCreateTorrent(files, piece_size, flags)
        created.append(ct)
        return ct

    if version == "2.1":
        module.create_file_entry = FakeFileEntry
        create_torrent_21.v1_only = FakeCreateTorrent.v1_only
        module.create_torrent = create_torrent_21
    else:
        class FakeFileStorage:
            def __init__(self):
                self.files = []

        def add_files(fs, path, predicate=None, flags=0):
            root = Path(path)
            for item in sorted(p for p in root.rglob("*") if p.is_file()):
                if predicate is None or predicate(str(item)):
                    fs.files.append(FakeFileEntry(
                        f"{root.name}/{item.relative_to(root).as_posix()}",
                        item.stat().st_size,
                    ))

        def create_torrent_20(fs, piece_size=0):
            ct = FakeCreateTorrent(fs.files, piece_size, 0)
            created.append(ct)
            return ct

        module.file_storage = FakeFileStorage
        module.add_files = add_files
        module.create_torrent = create_torrent_20

    module.set_piece_hashes = set_piece_hashes
    module.bencode = bencode.encode
    module.created = created
    return module


class TestLibtorrentCompat(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name) / "Serie"
        self.target = self.base / TORRENT_NAME
        self.target.mkdir(parents=True)
        (self.target / "Serie.S01E01.mkv").write_bytes(os.urandom(300_000))
        (self.target / "Serie.S01E02.mkv").write_bytes(os.urandom(200_000))
        (self.target / "screenshots").mkdir()
        (self.target / "screenshots" / "capa.jpg").write_bytes(b"jpg")
        (self.target / "Torrents").mkdir()
        (self.target / "Torrents" / "velho.torrent").write_bytes(b"tor")

    def tearDown(self):
        self.tmp.cleanup()

    def _create(self, **kwargs):
        from core.torrent_creator import create_torrent
        params = dict(announce=TRACKER, name=TORRENT_NAME, parent_dir=self.base,
                      piece_length=1 << 18, creation_date=1700000000)
        params.update(kwargs)
        return create_torrent(self.target, **params)

    def test_api_21_gera_v1_e_respeita_filtro_de_auxiliares(self):
        fake = _fake_libtorrent("2.1")
        with mock.patch.dict(sys.modules, {"libtorrent": fake}):
            result = self._create(announce=f"{TRACKER}?passkey=ABC123", comment="teste")
        self.assertEqual(result.status, "ok", result.message)
        self.assertEqual(result.backend, "libtorrent")
        self.assertEqual(result.file_count, 2)
        self.assertEqual(result.total_size, 500_000)
        ct = fake.created[0]
        self.assertEqual(ct.flags, fake.create_torrent.v1_only)
        self.assertEqual(ct.piece_size, 1 << 18)
        self.assertEqual(sorted(f.filename for f in ct.files),
                         [f"{TORRENT_NAME}/Serie.S01E01.mkv",
                          f"{TORRENT_NAME}/Serie.S01E02.mkv"])
        self.assertEqual(ct.creation_date, 1700000000)
        self.assertTrue(ct.private)
        self.assertIn("ABC123", ct.trackers[0])
        meta = read_torrent(result.torrent_path)
        self.assertEqual(meta["files"], [
            {"path": "Serie.S01E01.mkv", "length": 300_000},
            {"path": "Serie.S01E02.mkv", "length": 200_000},
        ])
        self.assertEqual(meta["info_hash"], result.info_hash)
        ok, problems, _ = verify_torrent(result.torrent_path)
        self.assertTrue(ok, problems)

    def test_api_21_include_aux_inclui_tudo(self):
        fake = _fake_libtorrent("2.1")
        with mock.patch.dict(sys.modules, {"libtorrent": fake}):
            result = self._create(include_aux=True)
        self.assertEqual(result.status, "ok", result.message)
        self.assertEqual(result.file_count, 4)
        self.assertEqual(len(fake.created[0].files), 4)

    def test_api_20_usa_file_storage_com_filtro(self):
        fake = _fake_libtorrent("2.0")
        with mock.patch.dict(sys.modules, {"libtorrent": fake}):
            result = self._create()
        self.assertEqual(result.status, "ok", result.message)
        self.assertEqual(result.backend, "libtorrent")
        self.assertEqual(result.file_count, 2)
        self.assertEqual(sorted(f.filename for f in fake.created[0].files),
                         [f"{TORRENT_NAME}/Serie.S01E01.mkv",
                          f"{TORRENT_NAME}/Serie.S01E02.mkv"])

    def test_falha_do_libtorrent_cai_no_backend_interno(self):
        fake = _fake_libtorrent("2.1")
        original_create = fake.create_torrent

        def broken_create(files, piece_size=0, flags=0):
            ct = original_create(files, piece_size, flags)
            ct.break_generate = True
            return ct

        fake.create_torrent = broken_create
        with mock.patch.dict(sys.modules, {"libtorrent": fake}):
            result = self._create()
        self.assertEqual(result.status, "ok", result.message)
        self.assertEqual(result.backend, "builtin")
        self.assertEqual(result.file_count, 2)
        meta = read_torrent(result.torrent_path)
        self.assertEqual(meta["info_hash"], result.info_hash)


@unittest.skipUnless(shutil.which("mktorrent"), "mktorrent não instalado")
class TestMktorrentParity(unittest.TestCase):
    def test_info_dict_identical_to_mktorrent(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp) / "Serie"
            target = base / TORRENT_NAME
            target.mkdir(parents=True)
            (target / "Serie.S01E01.mkv").write_bytes(os.urandom(1_200_000))
            (target / "Serie.S01E02.mkv").write_bytes(os.urandom(900_000))

            result = create_torrent(
                target, announce=TRACKER, name=TORRENT_NAME, parent_dir=base,
                piece_length=1 << 22, creation_date=1700000000,
            )
            self.assertEqual(result.status, "ok", result.message)
            mine = result.torrent_path.read_bytes()
            result.torrent_path.unlink()

            out = base / "Torrents" / f"{TORRENT_NAME}.torrent"
            subprocess.run(
                ["mktorrent", "-p", "-l", "22", "-a", TRACKER, "-o", str(out), str(target)],
                check=True, capture_output=True,
            )
            mine_info = bencode.decode(mine)[b"info"]
            mkt_info = bencode.decode(out.read_bytes())[b"info"]
            self.assertEqual(bencode.encode(mine_info), bencode.encode(mkt_info))
            self.assertEqual(read_torrent(out)["info_hash"], result.info_hash)


if __name__ == "__main__":
    unittest.main(verbosity=2)
