from __future__ import annotations

import gzip
import json

import pytest

from barcoach.raw import RawStore


def test_write_then_read_roundtrip(tmp_path):
    raw = RawStore(tmp_path)
    raw.write("abc", "match", {"id": "abc", "n": 1})
    assert raw.read("abc", "match") == {"id": "abc", "n": 1}


def test_files_are_gzipped_json_per_match(tmp_path):
    raw = RawStore(tmp_path)
    raw.write("abc", "events", {"teamStats": []})
    path = tmp_path / "abc" / "events.json.gz"
    assert path.exists()
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        assert json.load(fh) == {"teamStats": []}


def test_has_reports_presence(tmp_path):
    raw = RawStore(tmp_path)
    assert raw.has("abc", "events") is False
    raw.write("abc", "events", {})
    assert raw.has("abc", "events") is True


def test_has_events_shorthand(tmp_path):
    raw = RawStore(tmp_path)
    assert raw.has_events("abc") is False
    raw.write("abc", "events", {})
    assert raw.has_events("abc") is True


def test_write_is_atomic_leaves_no_temp_file(tmp_path):
    raw = RawStore(tmp_path)
    raw.write("abc", "match", {"x": 1})
    names = sorted(p.name for p in (tmp_path / "abc").iterdir())
    assert names == ["match.json.gz"]


def test_write_overwrites(tmp_path):
    raw = RawStore(tmp_path)
    raw.write("abc", "match", {"v": 1})
    raw.write("abc", "match", {"v": 2})
    assert raw.read("abc", "match") == {"v": 2}


def test_game_ids_lists_directories(tmp_path):
    raw = RawStore(tmp_path)
    raw.write("b", "match", {})
    raw.write("a", "match", {})
    assert raw.game_ids() == ["a", "b"]


def test_interrupted_write_leaves_no_cache_hit(tmp_path, monkeypatch):
    raw = RawStore(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("crash mid-write")

    monkeypatch.setattr("barcoach.raw.json.dumps", boom)
    with pytest.raises(RuntimeError):
        raw.write("abc", "events", {"teamStats": [1]})
    assert raw.has_events("abc") is False
    assert not (tmp_path / "abc" / "events.json.gz").exists()


def test_identical_payload_produces_identical_bytes(tmp_path):
    raw = RawStore(tmp_path)
    raw.write("abc", "match", {"id": "abc", "n": 1})
    path = tmp_path / "abc" / "match.json.gz"
    first_bytes = path.read_bytes()
    first_mtime_ns = path.stat().st_mtime_ns

    raw.write("abc", "match", {"id": "abc", "n": 1})

    assert path.read_bytes() == first_bytes
    assert path.stat().st_mtime_ns == first_mtime_ns


def test_game_ids_ignores_dirs_without_match_file(tmp_path):
    raw = RawStore(tmp_path)
    (tmp_path / "junk").mkdir()
    raw.write("a", "match", {})
    assert raw.game_ids() == ["a"]
