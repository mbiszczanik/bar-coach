from __future__ import annotations

import json
import re
from pathlib import Path

TEMPLATE = Path(__file__).resolve().parents[1] / "templates" / "cheat-card.html"


def test_template_card_data_is_valid() -> None:
    html = TEMPLATE.read_text(encoding="utf-8")
    block = re.search(r'<script type="application/json" id="card-data">(.*?)</script>', html, re.S)
    assert block, "card-data JSON block missing"
    assert "<" not in block.group(1), "a raw < can close the data block; write it as \\u003c"
    cards = json.loads(block.group(1))["cards"]
    assert cards
    for card in cards:
        assert card["position"]
        assert 1 <= len(card["checks"]) <= 3
        for check in card["checks"]:
            assert re.fullmatch(r"\d{1,2}:\d{2}", check["at"])
            assert check["do"]
