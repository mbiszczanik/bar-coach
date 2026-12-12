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


def test_escape_guidance_keeps_payload_inert() -> None:
    html = TEMPLATE.read_text(encoding="utf-8")
    assert "as \\u003c" in html, "the editing note must show the literal \\u003c escape"
    payload = {"cards": [{"position": "x", "checks": [{"at": "5:00", "do": "</script><script>alert(1)</script>"}]}]}
    block = json.dumps(payload).replace("<", "\\u003c")
    assert "</script" not in block
    assert json.loads(block) == payload
