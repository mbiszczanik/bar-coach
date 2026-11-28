"""Playbook HTML: one local page with every position playbook and its numbers.

A view, never a source: the markdown playbooks and the database are read,
nothing is written but the page. Numbers use the same top-quartile cohort and
the same line split (`select_variant`) as `/analyze` data targets. Format:
docs/playbooks.md.
"""

from __future__ import annotations

import html
import math
import re
import statistics
from dataclasses import dataclass, field
from pathlib import Path

from barcoach.playbook import DATA_TARGET_MIN_N, Playbook, PlaybookItem, select_variant, variant_items
from barcoach.store import Store

MY_LAST = 40             # the user's last N matches per position (the trends window)
MIN_MINE = 10            # fewer of the user's matches on a position -> prose only
TOP_QUANTILE = 0.75      # the top quartile, as for data targets
SHARE_GAP = 0.25         # a play row is highlighted when the user's share differs by this much
AXIS_S = 16 * 60         # tempo chart axis: 0:00-16:00
LEADER_MIN_GAMES = 10    # games on the position to enter the players-to-watch table
LEADER_TOP = 10
GEX = "https://gex.honu.pw"


# -- numbers ---------------------------------------------------------------------

@dataclass(frozen=True)
class StepView:
    id: str
    stage: str
    note: str | None
    optional: bool
    rule_s: float | None            # target_s from the file
    top_share: float | None         # share of the line's top-quartile teams that reached it
    q25: float | None               # quartiles of their start times; None below DATA_TARGET_MIN_N
    q50: float | None
    q75: float | None
    my_share: float | None          # share of the user's matches on the line that reached it
    my_median: float | None


@dataclass(frozen=True)
class LineView:
    name: str | None                # None for a playbook without variants
    note: str | None
    top_n: int
    top_share: float | None         # of the whole top quartile on the position
    my_n: int
    my_share: float | None          # of the user's matches on the position
    steps: tuple[StepView, ...]


@dataclass
class PositionView:
    map_name: str
    spot: str
    path: str                       # repo-relative playbook path
    title: str
    top_n: int = 0
    my_n: int = 0
    newest: str | None = None       # start time of the newest match on the position
    lines: list[LineView] = field(default_factory=list)
    note: str | None = None         # why there are no numbers, when there are none
    general_html: str = ""          # the playbook prose outside any "## Variant:" section
    variant_html: dict[str, str] = field(default_factory=dict)   # "## Variant: <name>" -> its prose
    leaders: list[Leader] = field(default_factory=list)


@dataclass(frozen=True)
class Leader:
    """A player on the position, scored as Gex scores its position leaderboard:
    win rate x average enemy skill."""
    rank: int
    user_id: int
    name: str
    games: int
    win_rate: float
    enemy_skill: float
    last_game: str                  # newest match on the position, for its replay
    is_me: bool

    @property
    def score(self) -> float:
        return self.win_rate * self.enemy_skill


def _nearest_rank(sorted_xs: list[float], q: float) -> float:
    return sorted_xs[max(0, math.ceil(round(q * len(sorted_xs), 9)) - 1)]


def _share(k: int, n: int) -> float | None:
    return k / n if n else None


def _step(item: PlaybookItem, top: list[dict[str, float]], mine: list[dict[str, float]]) -> StepView:
    hits = sorted(m[item.id] for m in top if item.id in m)
    quart = len(hits) >= DATA_TARGET_MIN_N
    my_hits = [m[item.id] for m in mine if item.id in m]
    return StepView(
        id=item.id, stage=item.stage, note=item.note, optional=item.optional, rule_s=item.target_s,
        top_share=_share(len(hits), len(top)),
        q25=_nearest_rank(hits, 0.25) if quart else None,
        q50=statistics.median(hits) if quart else None,      # the /analyze data target
        q75=_nearest_rank(hits, 0.75) if quart else None,
        my_share=_share(len(my_hits), len(mine)),
        my_median=statistics.median(my_hits) if my_hits else None,
    )


def position_view(store: Store, user_id: int, map_name: str, spot: str, pb: Playbook, *, min_mine: int = MIN_MINE,
                  version: int, path: str, title: str) -> PositionView:
    view = PositionView(map_name=map_name, spot=spot, path=path, title=title)
    _, top_rows = store.top_position_teams(map_name, spot, version=version, exclude_user=user_id,
                                           quantile=TOP_QUANTILE)
    mine_rows = store.my_position_matches(user_id, map_name, spot, version=version, limit=MY_LAST)
    view.top_n, view.my_n = len(top_rows), len(mine_rows)
    view.newest = mine_rows[0]["start_time"] if mine_rows else None
    if not top_rows:
        view.note = "No best-quartile data on this position, notes only."
        return view
    if len(mine_rows) < min_mine:
        view.note = f"You have {len(mine_rows)} matches here ({min_mine} needed), notes only."
        return view
    every = store.position_team_milestones(map_name, spot)
    top = [every.get((r["game_id"], r["team_id"]), {}) for r in top_rows]
    mine = [every.get((r["game_id"], r["team_id"]), {}) for r in mine_rows]
    variants = list(pb.variants) or [None]
    # the default (listed last in the file) is the main line: show it first
    for v in variants[-1:] + variants[:-1]:
        if v is None:
            on_top, on_mine = top, mine
        else:
            on_top = [m for m in top if select_variant(pb, m) == v]
            on_mine = [m for m in mine if select_variant(pb, m) == v]
        view.lines.append(LineView(
            name=None if v is None else v.name, note=None if v is None else v.note,
            top_n=len(on_top), top_share=_share(len(on_top), len(top)),
            my_n=len(on_mine), my_share=_share(len(on_mine), len(mine)),
            steps=tuple(_step(i, on_top, on_mine) for i in variant_items(pb, v)),
        ))
    return view


def leaders(store: Store, user_id: int, map_name: str, spot: str, *, min_games: int = LEADER_MIN_GAMES,
            top: int = LEADER_TOP) -> list[Leader]:
    """The best `top` players with at least `min_games` games on (map, spot), by
    win rate x average enemy skill (Gex's position leaderboard score), plus the user's own
    row when the user is not among them. Only matches in the user's history are known."""
    per: dict[int, dict] = {}
    for r in store.position_players(map_name, spot):
        e = per.setdefault(r["user_id"], {"name": r["name"], "n": 0, "w": 0, "es": [], "last": None, "t": ""})
        e["n"] += 1
        e["w"] += 1 if r["won"] else 0
        if r["enemy_skill"] is not None:
            e["es"].append(r["enemy_skill"])
        if (r["start_time"] or "") >= e["t"]:
            e["t"], e["last"], e["name"] = r["start_time"] or "", r["game_id"], r["name"]
    rows = [(u, e) for u, e in per.items() if e["n"] >= min_games and e["es"]]
    rows.sort(key=lambda x: (-(x[1]["w"] / x[1]["n"]) * statistics.mean(x[1]["es"]), x[1]["name"]))
    out = [Leader(rank=n + 1, user_id=u, name=e["name"], games=e["n"], win_rate=e["w"] / e["n"],
                  enemy_skill=statistics.mean(e["es"]), last_game=e["last"], is_me=u == user_id)
           for n, (u, e) in enumerate(rows)]
    best = out[:top]
    if not any(x.is_me for x in best):
        best += [x for x in out if x.is_me]
    return best


# -- markdown subset ----------------------------------------------------------------

_CODE = re.compile(r"`([^`]+)`")
_BOLD = re.compile(r"\*\*(.+?)\*\*")
_NUMBERED = re.compile(r"\d+\. (.*)")


def _inline(text: str) -> str:
    """Escape, then `code` and **bold** (never inside code); " -- " becomes an en dash."""
    parts = _CODE.split(text)
    out = []
    for n, part in enumerate(parts):
        esc = html.escape(part, quote=False)
        out.append(f"<code>{esc}</code>" if n % 2 else _BOLD.sub(r"<strong>\1</strong>", esc).replace(" -- ", " – "))
    return "".join(out)


def _strip_editing(lines: list[str]) -> list[str]:
    """Drop the H1 title, every ```yaml block and the "Editing the block" section."""
    out: list[str] = []
    skip_section = in_yaml = False
    for line in lines:
        s = line.strip()
        if in_yaml:
            in_yaml = s != "```"
            continue
        if s == "```yaml":
            in_yaml = True
            continue
        if line.startswith("# "):
            continue
        if line.startswith("## "):
            skip_section = line[3:].strip().lower().startswith(("editing the block", "edycja bloku"))
        if not skip_section:
            out.append(line)
    return out


def _cells(row: str) -> list[str]:
    return [c.strip() for c in row.strip().strip("|").split("|")]


def markdown_html(text: str) -> str:
    """The playbook subset: ##-#### headings, paragraphs, `-` lists (one nested
    level, 2-space continuation lines), pipe tables, fenced code, `code` and
    **bold**. Everything is escaped; anything else stays as text."""
    return _blocks_html(_strip_editing(text.splitlines()))


# Polish headings stay accepted as aliases for existing local playbooks
_VARIANT = re.compile(r"## (?:Variant|Wariant):\s*(.+?)\s*$")


def split_sections(text: str) -> tuple[str, dict[str, str]]:
    """(general HTML, {variant name: HTML}). A `## Variant: <name>` section runs
    until the next `##` heading and becomes that variant's tab (the heading itself
    is the tab label, so it is dropped); everything else -- the intro and every
    other `##` section, `## General` included -- is general. Names keep their case;
    match them to playbook variants case-insensitively."""
    general: list[str] = []
    variants: dict[str, list[str]] = {}
    current = general
    for line in _strip_editing(text.splitlines()):
        if line.startswith("## "):
            m = _VARIANT.match(line)
            if m:
                current = variants.setdefault(m.group(1), [])
                continue
            current = general
            if line[3:].strip().lower() in ("general", "og\u00f3lne", "ogolne"):
                continue                     # the tab is called that already
        current.append(line)
    return _blocks_html(general), {k: _blocks_html(v) for k, v in variants.items()}


def _blocks_html(lines: list[str]) -> str:
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        s = line.strip()
        if not s:
            i += 1
        elif s.startswith("```"):
            j = i + 1
            while j < len(lines) and lines[j].strip() != "```":
                j += 1
            out.append("<pre>" + html.escape("\n".join(lines[i + 1:j]), quote=False) + "</pre>")
            i = j + 1
        elif m := re.match(r"(#{2,4}) (.*)", line):
            level = len(m.group(1))
            out.append(f"<h{level + 1}>{_inline(m.group(2).strip())}</h{level + 1}>")
            i += 1
        elif s.startswith("|"):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            body = [r for r in rows[1:] if not re.fullmatch(r"\|?[\s:|-]+\|?", r.strip())]
            head = "".join(f"<th>{_inline(c)}</th>" for c in _cells(rows[0]))
            trs = "".join("<tr>" + "".join(f"<td>{_inline(c)}</td>" for c in _cells(r)) + "</tr>" for r in body)
            out.append(f'<div class="scroll"><table><thead><tr>{head}</tr></thead><tbody>{trs}</tbody></table></div>')
        elif s.startswith("- "):
            items: list[tuple[int, str]] = []         # (depth, text)
            while i < len(lines) and (lines[i].strip().startswith("- ") or
                                      (lines[i].startswith("  ") and lines[i].strip() and items)):
                cur = lines[i]
                if cur.strip().startswith("- "):
                    depth = 1 if len(cur) - len(cur.lstrip()) >= 2 else 0
                    items.append((depth, cur.strip()[2:]))
                else:
                    d, t = items[-1]
                    items[-1] = (d, t + " " + cur.strip())
                i += 1
            out.append(_list_html(items))
        elif _NUMBERED.match(line):
            steps: list[str] = []
            while i < len(lines) and (_NUMBERED.match(lines[i]) or
                                      (lines[i].startswith("  ") and lines[i].strip() and steps)):
                m = _NUMBERED.match(lines[i])
                if m:
                    steps.append(m.group(1))
                else:
                    steps[-1] += " " + lines[i].strip()
                i += 1
            out.append("<ol>" + "".join(f"<li>{_inline(x)}</li>" for x in steps) + "</ol>")
        else:
            para = [s]                    # the first line always goes in, so an indented heading cannot stall the loop
            i += 1
            while i < len(lines) and lines[i].strip() and not re.match(r"\s*(#{2,4} |\||- |```|\d+\. )", lines[i]):
                para.append(lines[i].strip())
                i += 1
            out.append(f"<p>{_inline(' '.join(para))}</p>")
    return "\n".join(out)


def _list_html(items: list[tuple[int, str]]) -> str:
    out = ["<ul>"]
    open_sub = False
    for n, (depth, text) in enumerate(items):
        if depth == 1 and not open_sub and n:
            out[-1] = out[-1].removesuffix("</li>")
            out.append("<ul>")
            open_sub = True
        elif depth == 0 and open_sub:
            out.append("</ul></li>")
            open_sub = False
        out.append(f"<li>{_inline(text)}</li>")
    if open_sub:
        out.append("</ul></li>")
    out.append("</ul>")
    return "".join(out)


# -- page --------------------------------------------------------------------------

def _mmss(s: float | None) -> str:
    if s is None:
        return "–"
    s = int(round(s))
    return f"{s // 60}:{s % 60:02d}"


def _pct(x: float | None) -> str:
    return "–" if x is None else f"{round(x * 100)} %"


def _pos(s: float) -> float:
    return round(min(max(s / AXIS_S, 0.0), 1.0) * 100, 2)


def _tempo_html(line: LineView) -> str:
    rows = []
    stage = None
    for st in line.steps:
        if st.optional:
            continue
        if st.stage != stage:
            stage = st.stage
            rows.append(f'<div class="stage">{html.escape(stage)}</div>')
        marks = []
        if st.q25 is not None and st.q75 is not None:
            marks.append(f'<span class="iqr" style="left:{_pos(st.q25)}%;width:{max(_pos(st.q75) - _pos(st.q25), 0.6)}%"></span>')
            marks.append(f'<span class="med" style="left:{_pos(st.q50)}%" title="best: {_mmss(st.q50)}"></span>')
        if st.rule_s is not None:
            marks.append(f'<span class="rule" style="left:{_pos(st.rule_s)}%" title="your rule: {_mmss(st.rule_s)}"></span>')
        if st.my_median is not None:
            cls = "me"
            if st.q25 is not None and st.q75 is not None:
                cls += " early" if st.my_median < st.q25 else (" late" if st.my_median > st.q75 else " ok")
            marks.append(f'<span class="{cls}" style="left:{_pos(st.my_median)}%" title="you: {_mmss(st.my_median)}"></span>')
        rows.append(
            f'<div class="row"><div class="lbl"><code>{html.escape(st.id)}</code></div>'
            f'<div class="track">{"".join(marks)}</div>'
            f'<div class="num"><span>{_mmss(st.q50)}</span> / <b>{_mmss(st.my_median)}</b>'
            f'<small>{_pct(st.top_share)} / {_pct(st.my_share)}</small></div></div>'
        )
    ticks = "".join(f'<span{" class=minor" if m % 4 else ""} style="left:{_pos(m * 60)}%">{m}:00</span>'
                    for m in range(0, 17, 2))
    return (f'<div class="tempo"><div class="row axis"><div class="lbl"></div><div class="track ticks">{ticks}</div>'
            f'<div class="num"><span>best</span> / <b>you</b></div></div>{"".join(rows)}</div>')


def _plays_html(line: LineView) -> str:
    opt = [s for s in line.steps if s.optional]
    if not opt:
        return ""
    trs = []
    for s in opt:
        gap = (s.top_share is not None and s.my_share is not None and abs(s.my_share - s.top_share) >= SHARE_GAP)
        trs.append(
            f'<tr{" class=gap" if gap else ""}><td><code>{html.escape(s.id)}</code></td>'
            f'<td>{_inline(s.note) if s.note else ""}</td>'
            f'<td>{_pct(s.top_share)}{", ~" + _mmss(s.q50) if s.q50 is not None else ""}</td>'
            f'<td>{_pct(s.my_share)}{", " + _mmss(s.my_median) if s.my_median is not None else ""}</td></tr>'
        )
    return ('<h4>Choices and plays</h4><div class="scroll"><table class="plays"><thead><tr><th>step</th><th>what</th>'
            f'<th>best: share, start</th><th>you: share, start</th></tr></thead><tbody>{"".join(trs)}</tbody></table></div>')


LEGEND = ('<p class="legend"><span class="k iqr"></span> middle half of the best '
          '<span class="k med"></span> their median <span class="k me ok"></span> you (median) '
          '<span class="k rule"></span> your rule · numbers: start best / you, below: how many do it</p>')


def _tabs(group: str, items: list[tuple[str, str]], cls: str, default: str | None = None) -> str:
    """A tab strip: `items` are (key, label HTML); panels carry the same data-group/data-key.
    `default` is the tab shown when nothing is remembered (else the first)."""
    buttons = "".join(f'<button type="button" role="tab" data-key="{html.escape(k)}" aria-selected="false">{label}</button>'
                      for k, label in items)
    dflt = f' data-default="{html.escape(default)}"' if default else ""
    return f'<nav class="tabs {cls}" role="tablist" data-group="{group}"{dflt}>{buttons}</nav>'


def _line_panel(l: LineView) -> str:
    return f'{LEGEND}{_tempo_html(l)}{_plays_html(l)}'


def _leaders_html(v: PositionView) -> str:
    if not v.leaders:
        return ""
    trs = "".join(
        f'<tr{" class=me-row" if x.is_me else ""}><td>{x.rank}</td>'
        f'<td><a href="{GEX}/user/{x.user_id}">{html.escape(x.name)}</a>{" (you)" if x.is_me else ""}</td>'
        f'<td>{x.games}</td><td>{_pct(x.win_rate)}</td><td>{x.enemy_skill:.1f}</td><td>{x.score:.1f}</td>'
        f'<td><a href="{GEX}/match/{html.escape(x.last_game)}">replay</a></td></tr>'
        for x in v.leaders)
    return ('<h3>Players to watch</h3><p class="legend">Score as in the Gex position ranking: win rate '
            f'&times; average enemy skill; at least {LEADER_MIN_GAMES} games on this position, only from matches in your '
            'history. "Replay" is their latest match here.</p><div class="scroll"><table><thead><tr><th>#</th>'
            '<th>player</th><th>games</th><th>wins</th><th>enemy skill</th><th>score</th><th></th></tr></thead>'
            f'<tbody>{trs}</tbody></table></div>')


def _position_html(v: PositionView, idx: int) -> str:
    head = (f'<header class="pos-head"><h2>{html.escape(v.title)}</h2><p class="meta">{html.escape(v.map_name)} · '
            f'best quartile: {v.top_n} teams · your matches: {v.my_n} (last {MY_LAST})'
            f'{" · newest " + html.escape(v.newest[:10]) if v.newest else ""}</p></header>')
    body = [head]
    if v.note:
        body.append(f'<p class="note">{html.escape(v.note)}</p>')
    group = f"pos{idx}"
    items = [("general", "General")]
    panels = [f'<div class="panel prose" data-group="{group}" data-key="general">{v.general_html}{_leaders_html(v)}'
              f'<p class="src">source: <code>{html.escape(v.path)}</code></p></div>']
    prose = {k.lower(): (k, h) for k, h in v.variant_html.items()}
    default = None
    for l in v.lines:
        key = (l.name or "line").lower()
        default = default or key
        label = (f'{html.escape(l.name)} <small>{_pct(l.top_share)} of the best</small>' if l.name else "Line")
        own = prose.pop(key, (None, ""))[1]
        data = f'<h3>Tempo and numbers</h3>{_line_panel(l)}'
        items.append((key, label))
        panels.append(f'<div class="panel" data-group="{group}" data-key="{html.escape(key)}">'
                      f'<p class="summary">{_inline(l.note) + " · " if l.note else ""}best: {l.top_n} teams '
                      f'({_pct(l.top_share)}) · you: {l.my_n} matches ({_pct(l.my_share)})</p>'
                      f'<div class="prose">{own}</div>{data}</div>')
    for key, (name, h) in prose.items():          # prose-only variants (no numbers for them)
        default = default or key
        items.append((key, html.escape(name)))
        panels.append(f'<div class="panel prose" data-group="{group}" data-key="{html.escape(key)}">{h}</div>')
    body.append(_tabs(group, items, "sub", default=default or "general"))
    body.extend(panels)
    return f'<section class="panel pos" id="pos-{idx}" data-group="pos" data-key="{idx}">{"".join(body)}</section>'


CSS = """
:root{--bg:#f7f7f5;--fg:#1d1d1b;--muted:#6b6b66;--card:#fff;--line:#e2e1dc;--accent:#2f6fde;
--ok:#2e8b57;--early:#2f6fde;--late:#d9822b;--iqr:#c9d7f2;--med:#1d1d1b;--rule:#b0379b;--gap:#fff3df}
@media (prefers-color-scheme:dark){:root{--bg:#161615;--fg:#ecebe6;--muted:#a3a29b;--card:#20201e;
--line:#34332f;--accent:#7aa7ff;--ok:#5cc58b;--early:#7aa7ff;--late:#f0a454;--iqr:#2f3d5c;--med:#ecebe6;
--rule:#e07bd0;--gap:#3a2f1c}}
*{box-sizing:border-box}html{-webkit-text-size-adjust:100%}
body{margin:0;background:var(--bg);color:var(--fg);font:15px/1.5 system-ui,-apple-system,"Segoe UI",sans-serif}
main{max-width:980px;margin:0 auto;padding:16px}
h1{font-size:20px;margin:4px 0 12px}h2{font-size:19px;margin:6px 0 2px}h3{font-size:16px;margin:22px 0 8px}
h4{font-size:15px;margin:18px 0 6px}h5{font-size:14px;margin:14px 0 4px}
.meta,.legend,.src,small{color:var(--muted);font-size:13px}
nav.tabs{display:flex;flex-wrap:wrap;gap:6px}
nav.top{position:sticky;top:0;background:var(--bg);padding:8px 0;z-index:2;border-bottom:1px solid var(--line)}
nav.sub{margin:10px 0 4px;padding-bottom:8px;border-bottom:1px dashed var(--line)}
nav button{font:inherit;border:1px solid var(--line);background:var(--card);color:var(--fg);border-radius:999px;
padding:4px 12px;cursor:pointer}
nav.sub button{font-size:14px;padding:3px 10px;border-radius:8px}
nav button small{color:inherit;opacity:.75;font-size:12px}
nav button[aria-selected=true]{background:var(--accent);border-color:var(--accent);color:#fff}
html.js .panel{display:none}html.js .panel.active{display:block}html:not(.js) nav.tabs{display:none}
.summary{margin:8px 0;color:var(--muted)}tr.me-row td{font-weight:600}
a{color:var(--accent)}.nums{font-variant-numeric:tabular-nums}
.note{background:var(--card);border:1px solid var(--line);border-radius:8px;padding:8px 12px}
.tempo{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:8px 10px}
.row{display:grid;grid-template-columns:minmax(90px,150px) 1fr 110px;gap:8px;align-items:center;min-height:26px}
.lbl code{font-size:12px;overflow-wrap:anywhere}
.track{position:relative;height:16px;border-left:1px solid var(--line);border-right:1px solid var(--line);
background:linear-gradient(to right,var(--line) 1px,transparent 1px) 0 0/12.5% 100%}
.track span{position:absolute;top:0;height:100%}
.iqr{background:var(--iqr);border-radius:3px}
.med{width:2px;margin-left:-1px;background:var(--med)}
.rule{width:2px;margin-left:-1px;background:var(--rule)}
.me{width:12px;height:12px!important;top:2px!important;margin-left:-6px;border-radius:50%;
background:var(--muted);border:2px solid var(--card)}
.me.ok{background:var(--ok)}.me.early{background:var(--early)}.me.late{background:var(--late)}
.num{font-size:13px;font-variant-numeric:tabular-nums;text-align:right;line-height:1.2}
.num small{display:block}
.axis .track{background:none;border:0;height:18px}.ticks span{transform:translateX(-50%);font-size:11px;color:var(--muted)}
.ticks span:first-child{transform:none}.ticks span:last-child{transform:translateX(-100%)}
.stage{font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:var(--muted);margin:8px 0 2px}
.legend .k{display:inline-block;width:14px;height:10px;vertical-align:middle;margin:0 3px 0 8px;border-radius:2px;position:static}
.legend .k.me{width:10px;height:10px!important;border:0;margin-left:8px}
.scroll{overflow-x:auto;-webkit-overflow-scrolling:touch;margin:10px 0}
table{border-collapse:collapse;width:100%;font-size:14px;background:var(--card)}
th,td{border:1px solid var(--line);padding:4px 8px;text-align:left;vertical-align:top}
th{font-weight:600}tr.gap td{background:var(--gap)}
code{font:12.5px ui-monospace,SFMono-Regular,Consolas,monospace}
pre{overflow-x:auto;background:var(--card);border:1px solid var(--line);padding:8px}
html:not(.js) .prose{margin-top:28px;border-top:1px solid var(--line)}
@media (max-width:560px){.row{grid-template-columns:84px 1fr 78px;gap:6px}body{font-size:14px}.ticks .minor{display:none}.lbl code{font-size:11px}}
"""

JS = """
(function(){var d=document.documentElement;d.classList.add('js');
function get(k){try{return localStorage.getItem(k)}catch(e){return null}}
function put(k,v){try{localStorage.setItem(k,v)}catch(e){}}
function show(g,k){
[].forEach.call(document.querySelectorAll('nav[data-group="'+g+'"] button'),function(b){b.setAttribute('aria-selected',b.dataset.key===k)});
[].forEach.call(document.querySelectorAll('.panel[data-group="'+g+'"]'),function(p){p.classList.toggle('active',p.dataset.key===k)});
put('tab:'+g,k)}
var h=(location.hash.match(/^#pos-([0-9]+)$/)||[])[1];
[].forEach.call(document.querySelectorAll('nav.tabs'),function(nav){var g=nav.dataset.group,bs=[].slice.call(nav.querySelectorAll('button'));
bs.forEach(function(b){b.addEventListener('click',function(){show(g,b.dataset.key)})});
var s=(g==='pos'&&h!==undefined)?h:get('tab:'+g);
var dk=nav.dataset.default||bs[0].dataset.key;
show(g,bs.some(function(b){return b.dataset.key===s})?s:dk)});
if(h!==undefined)setTimeout(function(){window.scrollTo(0,0)},0);})();
"""


def render_page(views: list[PositionView], *, generated_at: str) -> str:
    nav = _tabs("pos", [(str(i), html.escape(v.title)) for i, v in enumerate(views)], "top")
    sections = "".join(_position_html(v, i) for i, v in enumerate(views))
    return ("<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">"
            "<meta name=\"viewport\" content=\"width=device-width,initial-scale=1\">"
            f"<title>BAR playbooks</title><style>{CSS}</style></head><body><main>"
            f"<h1>Playbooks</h1><p class=\"meta\">generated {html.escape(generated_at)} by "
            "<code>barcoach render</code>, a view; the source is the files in <code>playbooks/</code></p>"
            f"{nav}{sections}</main><script>{JS}</script></body></html>\n")


def page_title(text: str, fallback: str) -> str:
    """The playbook's H1 without the map suffix ("Geo -- Supreme Isthmus v2.1" -> "Geo")."""
    for line in text.splitlines():
        if line.startswith("# "):
            return line[2:].split(" -- ")[0].strip() or fallback
    return fallback


def playbook_files(playbooks_dir: Path) -> list[Path]:
    return sorted(playbooks_dir.glob("*/*.md"))
