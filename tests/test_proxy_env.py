"""The test setup drops `[::1]` from NO_PROXY, which httpx 0.28.1 cannot parse."""

import os

import pytest

from tests.conftest import _sanitize_proxy_env, drop_ipv6_loopback


@pytest.mark.parametrize(
    ("before", "after"),
    [
        ("127.0.0.1,[::1],localhost", "127.0.0.1,localhost"),
        ("127.0.0.1,localhost,::1,[::1]", "127.0.0.1,localhost,::1"),
        ("127.0.0.1,localhost,::1", "127.0.0.1,localhost,::1"),
    ],
)
def test_drop_ipv6_loopback(before, after):
    assert drop_ipv6_loopback(before) == after


@pytest.mark.parametrize("name", ["NO_PROXY", "no_proxy"])
def test_sanitize_edits_set_variable(monkeypatch, name):
    monkeypatch.setenv(name, "a,[::1],b")
    _sanitize_proxy_env()
    assert os.environ[name] == "a,b"


def test_sanitize_leaves_unset_unset(monkeypatch):
    monkeypatch.delenv("NO_PROXY", raising=False)
    monkeypatch.delenv("no_proxy", raising=False)
    _sanitize_proxy_env()
    assert "NO_PROXY" not in os.environ and "no_proxy" not in os.environ


def test_sanitize_keeps_value_without_entry(monkeypatch):
    monkeypatch.setenv("NO_PROXY", " a , b ")
    _sanitize_proxy_env()
    assert os.environ["NO_PROXY"] == " a , b "
