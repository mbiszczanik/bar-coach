from __future__ import annotations

import time

import httpx
import pytest

from barcoach.gex import EVENT_INCLUDES, GexClient, GexError, RequestBudgetExceeded


def make_client(handler, fake_time, **kw) -> GexClient:
    """A GexClient whose HTTP goes to `handler(request) -> Response`."""
    return GexClient(
        base_url="https://gex.test",
        user_agent="bar-coach/test",
        transport=httpx.MockTransport(handler),
        sleep=fake_time.sleep,
        clock=fake_time.clock,
        **kw,
    )


def test_sends_descriptive_user_agent(fake_time):
    seen = {}

    def handler(request):
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, json=[])

    make_client(handler, fake_time).search_user("x")
    assert seen["ua"] == "bar-coach/test"


def test_game_events_sends_every_include_flag(fake_time):
    seen = {}

    def handler(request):
        seen["params"] = dict(request.url.params)
        seen["path"] = request.url.path
        return httpx.Response(200, json={"gameID": "abc"})

    out = make_client(handler, fake_time).game_events("abc")
    assert seen["path"] == "/api/game-event/abc"
    for flag in EVENT_INCLUDES:
        assert seen["params"][flag] == "true"
    assert out == {"gameID": "abc"}


def test_user_matches_hits_user_endpoint(fake_time):
    seen = {}

    def handler(request):
        seen["path"] = request.url.path
        return httpx.Response(200, json=[{"id": "m1"}])

    out = make_client(handler, fake_time).user_matches(9001)
    assert seen["path"] == "/api/match/user/9001"
    assert out == [{"id": "m1"}]


def test_game_events_returns_none_on_204(fake_time):
    def handler(request):
        return httpx.Response(204)

    assert make_client(handler, fake_time).game_events("nope") is None


def test_search_user_returns_empty_list_on_204(fake_time):
    def handler(request):
        return httpx.Response(204)

    assert make_client(handler, fake_time).search_user("nope") == []


def test_non_200_non_204_raises_gex_error(fake_time):
    def handler(request):
        return httpx.Response(404)

    with pytest.raises(GexError, match="HTTP 404"):
        make_client(handler, fake_time).search_user("a")


def test_non_json_200_raises_gex_error(fake_time):
    def handler(request):
        return httpx.Response(200, text="<html>maintenance</html>")

    with pytest.raises(GexError, match="non-JSON"):
        make_client(handler, fake_time).search_user("a")


def test_transport_error_raises_gex_error(fake_time):
    def handler(request):
        raise httpx.ConnectError("boom")

    client = make_client(handler, fake_time)
    with pytest.raises(GexError, match="ConnectError"):
        client.search_user("a")
    assert client.requests_made == 1


def test_search_user_quotes_name(fake_time):
    seen = {}

    def handler(request):
        # httpx's .path property percent-decodes for display; raw_path is
        # the actual encoded wire form, which is what we need to verify.
        seen["raw_path"] = request.url.raw_path
        seen["query"] = request.url.query
        return httpx.Response(200, json=[])

    make_client(handler, fake_time).search_user("a/b?c")
    assert seen["raw_path"] == b"/api/user/search/a%2Fb%3Fc"
    assert seen["query"] == b""


def test_throttle_waits_for_min_interval(fake_time):
    def handler(request):
        return httpx.Response(200, json=[])

    client = make_client(handler, fake_time, min_interval_s=1.0)
    client.search_user("a")
    client.search_user("b")
    client.search_user("c")
    # First call never sleeps; each following call must wait the full
    # interval because the fake clock does not advance on its own.
    assert fake_time.sleeps == [1.0, 1.0]


def test_throttle_waits_only_the_remainder(fake_time):
    def handler(request):
        return httpx.Response(200, json=[])

    client = make_client(handler, fake_time)
    client.search_user("a")
    fake_time.now += 0.4
    client.search_user("b")
    assert fake_time.sleeps == [pytest.approx(0.6)]


def test_throttle_does_not_wait_if_interval_already_elapsed(fake_time):
    def handler(request):
        return httpx.Response(200, json=[])

    client = make_client(handler, fake_time, min_interval_s=1.0)
    client.search_user("a")
    fake_time.now += 5.0
    client.search_user("b")
    assert fake_time.sleeps == []


def test_backoff_retries_on_429_then_succeeds(fake_time):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 3:
            return httpx.Response(429)
        return httpx.Response(200, json=[{"userID": 1}])

    client = make_client(handler, fake_time, min_interval_s=0.0)
    out = client.search_user("a")
    assert out == [{"userID": 1}]
    assert calls["n"] == 3
    assert fake_time.sleeps == [2.0, 4.0]  # 2**1, 2**2
    assert client.requests_made == 3


def test_huge_retry_after_raises(fake_time):
    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "86400"})

    client = make_client(handler, fake_time, min_interval_s=0.0)
    with pytest.raises(GexError, match="giving up"):
        client.search_user("a")
    assert fake_time.sleeps == []


def test_backoff_honours_retry_after(fake_time):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 2:
            return httpx.Response(429, headers={"Retry-After": "7"})
        return httpx.Response(200, json=[])

    client = make_client(handler, fake_time, min_interval_s=0.0)
    client.search_user("a")
    assert fake_time.sleeps == [7.0]


def test_backoff_and_throttle_do_not_stack(fake_time):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 2:
            return httpx.Response(429)
        return httpx.Response(200, json=[])

    client = make_client(handler, fake_time, min_interval_s=1.0)
    client.search_user("a")
    # The backoff sleep (2.0s) already satisfies the 1.0s throttle interval,
    # so no additional throttle sleep should be added.
    assert fake_time.sleeps == [2.0]


def test_backoff_gives_up_after_max_retries(fake_time):
    def handler(request):
        return httpx.Response(503)

    client = make_client(handler, fake_time, min_interval_s=0.0, max_retries=2)
    with pytest.raises(GexError, match="HTTP 503"):
        client.search_user("a")
    assert client.requests_made == 3  # 1 initial + 2 retries


def test_budget_is_enforced(fake_time):
    def handler(request):
        return httpx.Response(200, json=[])

    client = make_client(handler, fake_time, min_interval_s=0.0, request_budget=2)
    client.search_user("a")
    client.search_user("b")
    with pytest.raises(RequestBudgetExceeded):
        client.search_user("c")
    assert client.requests_made == 2


def test_retries_count_against_budget(fake_time):
    def handler(request):
        return httpx.Response(429)

    client = make_client(
        handler, fake_time, min_interval_s=0.0, request_budget=2, max_retries=5
    )
    with pytest.raises(RequestBudgetExceeded):
        client.search_user("a")
    assert client.requests_made == 2


def test_backoff_honours_retry_after_http_date(fake_time):
    from email.utils import formatdate

    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 2:
            return httpx.Response(429, headers={"Retry-After": formatdate(time.time() + 120, usegmt=True)})
        return httpx.Response(200, json=[])

    client = make_client(handler, fake_time, min_interval_s=0.0)
    client.search_user("a")
    assert 100 < fake_time.sleeps[0] <= 120


def test_past_or_garbled_retry_after_date_falls_back_to_backoff(fake_time):
    calls = {"n": 0}

    def handler(request):
        calls["n"] += 1
        if calls["n"] < 3:
            value = "Mon, 01 Jan 2001 00:00:00 GMT" if calls["n"] == 1 else "soon"
            return httpx.Response(429, headers={"Retry-After": value})
        return httpx.Response(200, json=[])

    client = make_client(handler, fake_time, min_interval_s=0.0)
    client.search_user("a")
    assert fake_time.sleeps == [2.0, 4.0]
