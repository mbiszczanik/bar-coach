"""Shared fixtures: invented API payloads, a fake clock, and a temp Config."""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from barcoach.config import Config

FIXTURES = Path(__file__).parent / "fixtures"

# IDs of the three matches in user_matches.json, in order.
PROCESSED_8V8 = "b9c017f5f787408b7644e4d18a563c73"
UNPROCESSED_8V8 = "d6d035511a53c2e3a82c5fbccc032e8d"
NON_8V8 = "fad7ca8caa6452104f2f5e8bbba9d5ef"


def drop_ipv6_loopback(value: str) -> str:
    """Drop the `[::1]` entry from a NO_PROXY list; httpx 0.28.1 rejects it."""
    return ",".join(e for e in value.split(",") if e.strip() != "[::1]")


def _sanitize_proxy_env() -> None:
    for name in ("NO_PROXY", "no_proxy"):
        value = os.environ.get(name)
        if value is not None and "[::1]" in value.split(","):
            os.environ[name] = drop_ipv6_loopback(value)


# At import, before any test creates an httpx client.
_sanitize_proxy_env()


@pytest.fixture
def user_matches() -> list[dict]:
    matches = json.loads((FIXTURES / "user_matches.json").read_text())
    return [{**m, "playerCount": len(m["players"])} for m in matches]   # Gex sends it; the generator does not


@pytest.fixture
def game_events() -> dict:
    return json.loads((FIXTURES / "game_events.json").read_text())


class FakeTime:
    """Deterministic clock + sleep. sleep() advances the clock and records calls."""

    def __init__(self) -> None:
        self.now = 1000.0
        # includes both throttle and backoff sleeps
        self.sleeps: list[float] = []

    def clock(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        assert seconds >= 0, seconds
        self.sleeps.append(seconds)
        self.now += seconds


@pytest.fixture
def fake_time() -> FakeTime:
    return FakeTime()


@pytest.fixture
def cfg(tmp_path) -> Config:
    return Config(user_id=1017, data_dir=tmp_path / "data")


@pytest.fixture(autouse=True)
def _contact_env(monkeypatch):
    """Network commands need contact info; tests that check its absence delete it."""
    monkeypatch.setenv("BARCOACH_CONTACT", "tests (discord: tester)")


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    """Tests must never reach gex.honu.pw. Any un-mocked HTTP fails fast."""
    def _blocked(self, request):
        raise RuntimeError(f"real network access blocked in tests: {request.url}")
    monkeypatch.setattr("httpx.HTTPTransport.handle_request", _blocked)


# Invented matches (raw layout) for Phase 2 tests.
SHORT_MATCH = "2d26e01e2c290d4c2b658f4dcdc2282a"   # 6 minutes: only the first checkpoint
FULL_MATCH = "ea162dcbf6066eab82676fa3ef1c00ba"    # 18 minutes: one team dies before the first checkpoint
GEO_MATCH = "a69ec7628ea235b5a8d65e24dd793ae5"    # 20 minutes: invented hand-off and self-tech scenarios
MY_USER_ID = 1001


@pytest.fixture
def fixture_raw():
    """A RawStore over tests/fixtures/matches (read-only use)."""
    from barcoach.raw import RawStore

    return RawStore(FIXTURES / "matches")
