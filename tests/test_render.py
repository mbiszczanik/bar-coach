from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

from barcoach import cli
from barcoach.compute import METRICS_VERSION
from barcoach.playbook import PlaybookItem, parse_playbook
from barcoach.render import (
    LineView,
    PositionView,
    StepView,
    _step,
    markdown_html,
    leaders,
    page_title,
    position_view,
    render_page,
    split_sections,
)
from barcoach.store import Store
from tests.test_cli import GEO_VARIANTS_PLAYBOOK, _seed_imported_history

MAP = "Supreme Isthmus v2.1"


# -- markdown subset -------------------------------------------------------------

DOC = """# Geo -- Supreme Isthmus v2.1

Intro with **bold**, `code with **stars**` and a <script>alert(1)</script> tag.
Second line of the same paragraph -- with a dash.

## Section

- item one
  continues here
- item two
  - nested a
  - nested b
- item three

| do | wiatraki |
|---|---|
| 2:00 | **5** |

### Sub

```text
raw <b>
```

## Editing the block

- editing notes, not for reading

```yaml
milestones:
  - id: t1_geo
```
"""


def test_markdown_subset():
    h = markdown_html(DOC)
    assert "Supreme Isthmus" not in h                                  # the H1 title is dropped
    assert "<p>Intro with <strong>bold</strong>, <code>code with **stars**</code> and a " \
           "&lt;script&gt;alert(1)&lt;/script&gt; tag. Second line of the same paragraph – with a dash.</p>" in h
    assert "<h3>Section</h3>" in h and "<h4>Sub</h4>" in h            # ## -> h3 under the position's h2
    assert "<li>item one continues here</li>" in h
    assert "<li>item two<ul><li>nested a</li><li>nested b</li></ul></li><li>item three</li>" in h
    assert "<thead><tr><th>do</th><th>wiatraki</th></tr></thead><tbody><tr><td>2:00</td><td><strong>5</strong></td></tr>" in h
    assert "<pre>raw &lt;b&gt;</pre>" in h
    assert "Editing" not in h and "editing notes" not in h and "milestones" not in h


def test_split_sections_and_numbered_lists():
    text = ("# Geo -- Map\n\nIntro.\n\n## Ogólne\n\n### Tips\n\n1. first\n   still first\n2. second\n\n"
            "## Wariant: eko\n\n### Start\n\nEko text.\n\n## Budowle\n\nGeneral again.\n\n"
            "## Wariant: self-tech\n\nST text.\n\n## Edycja bloku\n\nhidden\n")
    general, variants = split_sections(text)
    assert general == ("<p>Intro.</p>\n<h4>Tips</h4>\n<ol><li>first still first</li><li>second</li></ol>\n"
                       "<h3>Budowle</h3>\n<p>General again.</p>")     # "## General" is the tab itself
    assert variants == {"eko": "<h4>Start</h4>\n<p>Eko text.</p>", "self-tech": "<p>ST text.</p>"}


def test_page_title():
    assert page_title(DOC, "geo") == "Geo"
    assert page_title("no heading", "second-front") == "second-front"


# -- numbers -----------------------------------------------------------------------

def test_step_quartiles_need_five_teams():
    item = PlaybookItem(id="t2_mex", stage="eko", target_s=300.0)
    top = [{"t2_mex": float(s)} for s in (300, 310, 320, 330, 340, 350, 360, 370)] + [{}, {}]
    mine = [{"t2_mex": 320.0}, {"t2_mex": 400.0}, {}]
    st = _step(item, top, mine)
    assert st.top_share == 0.8 and (st.q25, st.q50, st.q75) == (310.0, 335.0, 350.0)   # nearest rank; median
    assert st.my_share == pytest.approx(2 / 3) and st.my_median == 360.0 and st.rule_s == 300.0
    few = _step(item, top[:4], mine)
    assert few.top_share == 1.0 and few.q50 is None and few.q25 is None


def test_position_view_splits_lines_like_analyze(tmp_path, fixture_raw, monkeypatch):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    pb = parse_playbook(GEO_VARIANTS_PLAYBOOK, Path("geo.md"))
    with Store(tmp_path / "data" / "barcoach.db") as store:
        v = position_view(store, MY_USER_ID, MAP, "geo", pb, min_mine=1, version=METRICS_VERSION, path="p", title="Geo")
        short = position_view(store, MY_USER_ID, MAP, "geo", pb, version=METRICS_VERSION, path="p", title="Geo")
    assert (v.top_n, v.my_n, v.note) == (3, 1, None)
    eko, st = v.lines                                                  # the default line first
    assert (eko.name, eko.top_n, eko.my_n, eko.my_share) == ("eko", 0, 1, 1.0)
    assert (st.name, st.top_n, st.top_share, st.my_n) == ("self-tech", 3, 1.0, 0)
    assert [s.id for s in st.steps] == ["t1_geo", "t2_lab", "bomber_pack"]
    assert next(s for s in eko.steps if s.id == "metal_donated").my_median == 270.0
    assert short.lines == [] and "10 needed" in short.note           # 1 of the user's matches < 10: prose only


def test_leaders_score_like_gex(tmp_path, fixture_raw, monkeypatch):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    with Store(tmp_path / "data" / "barcoach.db") as store:
        rows = store.position_players(MAP, "geo")
        board = leaders(store, MY_USER_ID, MAP, "geo", min_games=1)
        none = leaders(store, MY_USER_ID, MAP, "geo")                  # nobody has 10 Geo games in the fixtures
    assert len(rows) == 6 and all(r["enemy_skill"] is not None for r in rows)   # 2 Geo in each of 3 fixture matches
    assert none == []
    assert [x.rank for x in board] == list(range(1, len(board) + 1))
    assert all(a.score >= b.score for a, b in zip(board, board[1:]))
    me = next(x for x in board if x.is_me)
    r = next(r for r in rows if r["user_id"] == MY_USER_ID)
    assert me.games == 1 and me.win_rate == (1.0 if r["won"] else 0.0) and me.enemy_skill == pytest.approx(r["enemy_skill"])
    assert me.last_game == r["game_id"]


# -- page --------------------------------------------------------------------------

class _Balanced(HTMLParser):
    VOID = {"meta", "br", "img", "input", "link", "hr"}

    def __init__(self):
        super().__init__()
        self.stack: list[str] = []
        self.urls: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.urls += [v for k, v in attrs if k in ("src", "href") and v]
        if tag not in self.VOID:
            self.stack.append(tag)

    def handle_endtag(self, tag):
        assert self.stack and self.stack[-1] == tag, f"</{tag}> closes <{self.stack[-1] if self.stack else None}>"
        self.stack.pop()


def _keys(page: str, group: str) -> list[str]:
    nav = re.search(rf'<nav class="tabs [a-z]+" role="tablist" data-group="{group}"[^>]*>(.*?)</nav>', page).group(1)
    return re.findall(r'data-key="([^"]+)"', nav)


def _view(title: str, **kw) -> PositionView:
    step = StepView(id="t2_mex", stage="eko", note="a <note>", optional=False, rule_s=240.0, top_share=0.9,
                    q25=300.0, q50=310.0, q75=330.0, my_share=0.8, my_median=400.0)
    play = StepView(id="bomber_pack", stage="zagrania", note=None, optional=True, rule_s=None, top_share=0.4,
                    q25=None, q50=None, q75=None, my_share=0.0, my_median=None)
    line = LineView(name="eko", note="hand-off", top_n=10, top_share=0.8, my_n=9, my_share=0.9, steps=(step, play))
    other = LineView(name="self-tech", note=None, top_n=2, top_share=0.2, my_n=1, my_share=0.1, steps=(step,))
    return PositionView(map_name=MAP, spot=title.lower(), path=f"playbooks/x/{title}.md", title=title,
                        top_n=10, my_n=10, lines=[line, other], general_html="<p>general</p>",
                        variant_html={"Eko": "<p>eko steps</p>", "Pressure": "<p>no numbers</p>"}, **kw)


def test_page_is_self_contained_and_balanced():
    page = render_page([_view("Geo"), _view("Tech", note="few <matches>")], generated_at="2026-10-11T10:00:00+00:00")
    p = _Balanced()
    p.feed(page)
    assert p.stack == [] and p.urls == []                              # balanced, no external files
    assert "http" not in re.sub(r"<p class=\"meta\">.*?</p>", "", page)
    assert _keys(page, "pos") == ["0", "1"] and 'id="pos-0"' in page and 'id="pos-1"' in page
    # every position gets its own strip: one tab per line, default line first, then the notes
    # every position: General, one tab per line, then prose-only variants; the default line opens first
    assert _keys(page, "pos0") == ["general", "eko", "self-tech", "pressure"] == _keys(page, "pos1")
    assert 'data-group="pos0" data-default="eko"' in page
    general = re.search(r'<div class="panel prose" data-group="pos0" data-key="general">(.*?)</div>', page).group(1)
    assert "<p>general</p>" in general
    eko = re.search(r'<div class="panel" data-group="pos0" data-key="eko">(.*?)<h3>Tempo', page, re.S).group(1)
    assert "<p>eko steps</p>" in eko                                   # "## Variant: Eko" matches line "eko"
    assert '<div class="panel prose" data-group="pos0" data-key="pressure"><p>no numbers</p></div>' in page
    assert "few &lt;matches&gt;" in page and "a &lt;note&gt;" not in page   # optional notes only in the plays table
    assert 'class="me late"' in page                                   # 6:40 after the middle half (5:00-5:30)
    assert "<tr class=gap>" in page                                    # bombers: 40 % vs 0 %
    assert 'class="rule"' in page and "4:00" in page


# -- command -----------------------------------------------------------------------

def test_render_writes_the_default_page(capsys, monkeypatch, tmp_path, fixture_raw):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=GEO_VARIANTS_PLAYBOOK)
    (tmp_path / "playbooks" / "supreme-isthmus-v2-1" / "nowhere.md").write_text(
        "# Nowhere\n\n```yaml\nmilestones:\n  - id: t1_geo\n```\n", encoding="utf-8")
    capsys.readouterr()
    assert cli.main(["render", "--root", str(tmp_path)]) == 0
    out = tmp_path / "build" / "playbooks.html"
    assert capsys.readouterr().out.strip() == str(out)
    page = out.read_text(encoding="utf-8")
    assert _keys(page, "pos") == ["0", "1"]
    nowhere = re.search(r'<section class="panel pos" id="pos-1".*?</section>', page, re.S).group(0)
    assert _keys(page, "pos1") == ["general"] and "No computed matches on this position, notes only." in nowhere   # prose only


def test_render_exit_codes(capsys, monkeypatch, tmp_path, fixture_raw):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    (tmp_path / "data").mkdir()
    assert cli.main(["render", "--root", str(tmp_path)]) == 6          # nothing computed
    assert "run compute" in capsys.readouterr().err
    _seed_imported_history(tmp_path / "r", fixture_raw, playbook="```yaml\nmilestones:\n  - id: warp_drive\n```\n")
    assert cli.main(["render", "--root", str(tmp_path / "r")]) == 7    # malformed playbook
    assert "unknown milestone" in capsys.readouterr().err
    monkeypatch.delenv("BARCOACH_USER_ID")
    assert cli.main(["render", "--root", str(tmp_path / "r")]) == 2


def test_without_playbooks_render_points_to_the_docs_and_analyze_still_works(capsys, monkeypatch, tmp_path, fixture_raw):
    import json
    from tests.conftest import GEO_MATCH, MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=None)
    capsys.readouterr()
    assert cli.main(["render", "--root", str(tmp_path)]) == 6
    assert "docs/playbooks.md" in capsys.readouterr().err
    assert cli.main(["analyze", GEO_MATCH[:8], "--root", str(tmp_path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["playbook"] is None


def test_polish_variant_heading_still_makes_a_tab():
    general, variants = split_sections("## Wariant: eko\n\nText.\n\n## Ogólne\n\nG.\n\n## Edycja bloku\n\nhidden\n")
    assert variants == {"eko": "<p>Text.</p>"} and general == "<p>G.</p>"


def test_english_variant_heading_makes_a_tab():
    _, variants = split_sections("## Variant: eco\n\nText.\n")
    assert variants == {"eco": "<p>Text.</p>"}


def test_english_editing_section_is_hidden():
    h = markdown_html("## Editing the block\n\nhidden\n\n## Next\n\nshown\n")
    assert "hidden" not in h and "shown" in h


def test_html_has_no_polish_labels(monkeypatch, tmp_path, fixture_raw):
    from tests.conftest import MY_USER_ID

    monkeypatch.setenv("BARCOACH_USER_ID", str(MY_USER_ID))
    _seed_imported_history(tmp_path, fixture_raw, playbook=GEO_VARIANTS_PLAYBOOK)
    assert cli.main(["render", "--root", str(tmp_path)]) == 0
    page = (tmp_path / "build" / "playbooks.html").read_text(encoding="utf-8")
    for word in ["Gracze", "meczów", "najlepsi", "Ogólne", "Linia", "powtórka", "Tempo i liczby"]:
        assert word not in page
    assert 'lang="en"' in page and "<title>BAR playbooks</title>" in page


def test_indented_heading_or_list_does_not_stall_the_paragraph_loop():
    h = markdown_html("# T\n\n  ## Indented\n  1. step\ntext")
    assert "## Indented" in h and "step" in h and "text" in h
