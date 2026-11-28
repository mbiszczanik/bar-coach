import gzip
import json
from pathlib import Path


def test_generated_fixtures_are_reproducible_without_replays(tmp_path):
    from tools.generate_fixtures import generate
    generate(tmp_path)
    tracked = Path(__file__).parent / "fixtures"
    expected = sorted(p.relative_to(tracked) for p in tracked.rglob("*") if p.name.endswith((".json", ".json.gz")))
    actual = sorted(p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file())
    assert actual == expected
    for name in actual:
        actual_data = (tmp_path / name).read_bytes()
        expected_data = (tracked / name).read_bytes()
        if name.name.endswith('.gz'):
            actual_data = gzip.decompress(actual_data)
            expected_data = gzip.decompress(expected_data)
        assert actual_data == expected_data, str(name)


def test_invented_match_has_hand_calculable_income_and_sharing(tmp_path):
    from tools.generate_fixtures import generate, GEO_MATCH
    from barcoach.raw import RawStore
    from barcoach.events import MatchEvents
    from barcoach.metrics import team_checkpoint
    generate(tmp_path)
    ev = MatchEvents.from_raw(RawStore(tmp_path / "matches"), GEO_MATCH)
    row = team_checkpoint(ev, 12, 480, 300)
    assert row["metal_income_rate"] == 32
    assert row["metal_sent"] == 500
    assert row["units_received"] == 1
    assert row["metal_banked_avg"] == 112


def test_gzip_header_has_no_platform_filename_or_timestamp(tmp_path):
    from tools.generate_fixtures import generate, FULL_MATCH
    generate(tmp_path)
    data = (tmp_path / "matches" / FULL_MATCH / "events.json.gz").read_bytes()
    assert data[:10] == bytes.fromhex("1f8b08000000000002ff")
