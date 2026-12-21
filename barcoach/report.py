"""Render an Analysis (one match, one or more cohorts) as text or JSON.

The JSON is the /analyze skill's input; the text is for a human. Both are
ASCII. Cell = the user's value followed by one percentile (0-100, share of peers the user
beats) per cohort, in cohort order.
"""

from __future__ import annotations

import json
import math
from dataclasses import asdict, dataclass, field

from barcoach.benchmark import FINDINGS_MIN_N, MIN_METAL_PRODUCED, BenchRow, Finding, MatchBenchmark, pct100
from barcoach.constraints import ConstraintReport, find_constraints
from barcoach.explore import Signal, signal_tag
from barcoach.metrics import CHECKPOINTS_S, METRIC_NAMES
from barcoach.playbook import MilestoneResult, PlaybookReport

NAME_W = max(map(len, METRIC_NAMES)) + 1   # metric-name column width
VAL_W = 11                                 # formatted value width within a cell
TAG_W = 6                                  # percentile / tag width per cohort within a cell (incl. its leading space)


@dataclass
class Analysis:
    """Everything `analyze` knows about one match, for rendering.

    `cohorts` is ordered, primary first; each entry is a benchmark and its
    findings. `position` is {"start_spot": "P15" | None, "spot": "geo" | None}.
    `notes` are things that could not be computed and why: cohorts (from
    LookupError), or the playbook (a stale metrics version -- "playbook
    skipped: ...").
    `match_info` is a plain dict of JSON-serialisable values (keys read here:
    map, start_time, duration_frames, my_name; others pass through).
    `signals` are explore's verdicts for the user's (map, spot); empty when missing or stale (a note says so).
    """

    game_id: str
    match_info: dict
    my_team: int
    my_role: str | None
    position: dict
    won: bool | None
    cohorts: list[tuple[MatchBenchmark, list[Finding]]]
    notes: list[str] = field(default_factory=list)
    playbook: PlaybookReport | None = None   # the evaluated position playbook, if a file exists for the user's (map, spot)
    signals: dict[tuple[int, str], Signal] = field(default_factory=dict)


def cohort_label(bench: MatchBenchmark, match_info: dict) -> str:
    if bench.cohort == "role":
        return "same-role peers in this match"
    if bench.cohort == "all":
        return "all other players in this match"
    return f"{bench.spot} players on {match_info.get('map', '?')} in your history"


def _mmss(seconds: int) -> str:
    return f"{seconds // 60}:{seconds % 60:02d}"


def _fmt(v: float | None) -> str:
    if v is None:
        return "-"
    if abs(v) >= 1000:
        return f"{v:,.0f}"
    if abs(v) >= 10:
        return f"{v:.1f}"
    return f"{v:.2f}"


def _tag(r: BenchRow) -> str:
    """The percentile/tag part of a cell for one cohort, TAG_W - 1 wide; a
    literal space is added by the caller so a field-filling number can never
    merge with its neighbour (see the Phase 3 report review)."""
    if r.degenerate:
        return f"{'afk':>{TAG_W - 1}s}"
    if r.pct is None:
        return f"{'':>{TAG_W - 1}s}"
    return f"{pct100(r.pct):>{TAG_W - 1}d}"


def _cell(rows: list[BenchRow]) -> str:
    """One checkpoint cell across cohorts: the user's value (identical in every cohort), then one tag per cohort."""
    first = rows[0]
    # every cohort's row here comes from the same wide[my_team] lookup in benchmark_match,
    # so my_value (and degenerate) are identical across cohorts by construction.
    assert all(r.my_value == first.my_value for r in rows[1:])
    width = VAL_W + TAG_W * len(rows)
    if first.my_value is None:
        return f"{'null':>{width}s}"
    return f"{_fmt(first.my_value):>{VAL_W}s}" + "".join(" " + _tag(r) for r in rows)


def _signal_json(s: Signal | None) -> dict | None:
    return None if s is None else {"verdict": s.verdict, "concordance": s.concordance, "q": s.q}


def _constraints_json(cr: ConstraintReport) -> dict:
    return {
        "cohort": "spot",
        "checkpoints": [
            {
                "checkpoint_s": c.checkpoint_s,
                "binding": c.binding,
                "candidates": [
                    {
                        "name": k.name, "fires": k.fires, "strength": k.strength, "reason": k.reason,
                        "inputs": [asdict(i) for i in k.inputs],
                    }
                    for k in c.candidates
                ],
            }
            for c in cr.checkpoints
        ],
    }


def to_json(a: Analysis, *, include_rows: bool = False) -> str:
    """JSON document for the /analyze skill. Top-level keys:

    game_id, match (match_info + "position"), my_team, my_role, won,
    checkpoints_s, primary (name of cohorts[0]), cohorts {name: {label, peers,
    peer_count, rows, findings}}, notes, playbook: null, or {path, variant,
    variant_note, variant_n, milestones} (the variant keys are null for a
    playbook without variants) where each milestone has id, stage, at_s, target_s, target_source,
    target_n, hit_rate, status, ahead_of, note, optional.
    findings = every Finding field + rank_of (= n + 1) + signal ({verdict, concordance, q} from explore for the user's map position, or null).

    `include_rows` (default False): the full per-metric table is
    len(METRIC_NAMES) x 4 rows per cohort -- with three cohorts that is well
    past what the skill's Bash tool can read without truncation. When False,
    each cohort's "rows" key is omitted entirely (absent, not an empty list);
    pass True to get "rows" = every BenchRow field.

    constraints = {cohort: "spot", checkpoints: [{checkpoint_s, binding, candidates:
    [{name, fires, strength, reason, inputs: [{metric, value, n, median, pct, usable}]}]}]}
    for 5:00, 8:00 and 12:00 (barcoach.constraints); `binding` is one candidate name or
    null, and the reason for a null goes to `notes`. playbook.levers = [{constraint, do}].
    """
    cr = find_constraints(next((b for b, _ in a.cohorts if b.cohort == "spot"), None))
    doc = {
        "game_id": a.game_id,
        "match": dict(a.match_info, position=a.position),
        "my_team": a.my_team,
        "my_role": a.my_role,
        "won": a.won,
        "checkpoints_s": list(CHECKPOINTS_S),
        "primary": a.cohorts[0][0].cohort,
        "cohorts": {
            b.cohort: {
                "label": cohort_label(b, a.match_info),
                "peers": b.peers,
                "peer_count": b.peer_count,
                **({"rows": [asdict(r) for r in b.rows]} if include_rows else {}),
                "findings": [
                    dict(asdict(f), rank_of=f.n + 1, signal=_signal_json(a.signals.get((f.checkpoint_s, f.name))))
                    for f in fs
                ],
            }
            for b, fs in a.cohorts
        },
        "notes": a.notes + cr.notes,
        "constraints": _constraints_json(cr),
        "playbook": None if a.playbook is None else {
            "path": a.playbook.path,
            "variant": a.playbook.variant,
            "variant_note": a.playbook.variant_note,
            "variant_n": a.playbook.variant_n,
            "milestones": [asdict(r) for r in a.playbook.results],
            "levers": [asdict(l) for l in a.playbook.levers],
        },
    }
    return json.dumps(doc, indent=1, allow_nan=False)


def _secs(s: float | None) -> str:
    """m:ss, whole seconds, rounded UP. This is a display rounding only -- the
    `status` field is the authority on on-time/late, not a comparison of the
    rendered strings. Ceiling still guards the common case (an integer target
    like 240 against a fractional `at_s`: 240.5s must show 4:01, not 4:00);
    two fractional values that both round up to the same second (a data
    median of 150.2 against a hit at 150.6, say) can still print an equal
    'mine' and 'target' on a `late` row -- that is expected, not a bug."""
    if s is None:
        return "-"
    return _mmss(math.ceil(s))


def _source(r: MilestoneResult) -> str:
    """The source column: 'rule 90%' for a rule (plain 'rule' when the hit
    rate itself is unknown -- a rule target does not depend on history data),
    'data n=40 80%' for a data target, '- n=0 0%' when there is no target but
    a stat exists (even a true zero), else '-' (hit rate unknown)."""
    if r.target_source == "rule":
        return "rule" if r.hit_rate is None else f"rule {r.hit_rate:.0%}"
    if r.hit_rate is None:
        return "-"
    if r.target_source == "data":
        return f"data n={r.target_n} {r.hit_rate:.0%}"
    return f"- n={r.target_n} {r.hit_rate:.0%}"


def _playbook_lines(pb: PlaybookReport, spot: str) -> list[str]:
    lines = [
        f"playbook ({pb.path}) -- target: your rule, or the median of top-quartile "
        f"{spot} players on this map who reached it",
    ]
    if pb.variant is not None:
        note = f" -- {pb.variant_note}" if pb.variant_note else ""
        lines.append(f"  line: {pb.variant}{note}; top-quartile teams on this line: {pb.variant_n}")
    on_line = " on this line" if pb.variant is not None else ""
    lines.append(f"  source n/% = how many top-quartile players{on_line} reached the milestone at all, and what share")
    id_w = max(len("milestone"), max((len(r.id) for r in pb.results), default=0))
    stage_w = max(len("stage"), max((len(r.stage) for r in pb.results), default=0))
    lines.append(f"  {'milestone':{id_w}s} {'stage':{stage_w}s} {'mine':>6s}  {'target':>6s} {'source':18s} status")
    for r in pb.results:
        src = _source(r)
        ooo = f"  OUT OF ORDER: before {', '.join(r.ahead_of)}" if r.ahead_of else ""
        lines.append(f"  {r.id:{id_w}s} {r.stage:{stage_w}s} {_secs(r.at_s):>6s}  {_secs(r.target_s):>6s} {src:18s} {r.status}{ooo}")
    return lines


def render_text(a: Analysis) -> str:
    info = a.match_info
    lines: list[str] = []
    result = "won" if a.won else ("lost" if a.won is False else "result unknown")
    frames = info.get("duration_frames")
    dur_txt = _mmss(int(frames // 30)) if frames is not None else "?"
    lines.append(f"{info.get('map', '?')}  {info.get('start_time', '?')}  {dur_txt}  {result}")
    pos = a.position.get("spot")
    pos_txt = f"{pos} ({a.position.get('start_spot') or '?'})" if pos else "unknown"
    lines.append(f"you: {info.get('my_name', '?')} team {a.my_team}  position {pos_txt}  role {a.my_role or '-'}")
    for n in a.notes:
        lines.append(f"note: {n}")
    for b, findings in a.cohorts:
        lines.append("")
        lines.append(
            f"findings vs {cohort_label(b, info)} (peers: {b.peer_count}) -- pct = share of peers you beat, "
            "0-100, 50 = typical; n = usable peers:"
        )
        if not findings:
            lines.append(f"  none with n >= {FINDINGS_MIN_N}")
        for f in findings:
            tag = " consistent" if f.consistent else ""
            sig = signal_tag(a.signals.get((f.checkpoint_s, f.name)))
            lines.append(f"  {pct100(f.pct):3d}  {f.name:{NAME_W}s} @{_mmss(f.checkpoint_s)}  you {_fmt(f.my_value)} vs median {_fmt(f.median)}  rank {f.rank}/{f.n + 1}  n={f.n}{tag}  {sig}")
    if a.playbook is not None:
        # a.playbook is only ever set for a known (map, spot) -- see cli._playbook_for.
        lines.append("")
        lines.extend(_playbook_lines(a.playbook, a.position["spot"]))
    lines.append("")
    cell_w = VAL_W + TAG_W * len(a.cohorts)
    lines.append("pct order: " + " ".join(b.cohort for b, _ in a.cohorts))
    head = f"{'metric':{NAME_W}s}" + "".join(f"{_mmss(cp):>{cell_w}s}" for cp in CHECKPOINTS_S)
    lines.append(head)
    lines.append("-" * len(head))
    for name in METRIC_NAMES:
        cells = [_cell([b.row(cp, name) for b, _ in a.cohorts]) for cp in CHECKPOINTS_S]
        lines.append(f"{name:{NAME_W}s}" + "".join(cells))
    lines.append("")
    lines.append(
        "'null' = no value: checkpoint not observable (match over / team dead) or metric undefined "
        "there (apm at 5:00, first_t2_s before T2, commander_died_s / commander_selfd_s while alive)"
    )
    lines.append(f"'afk' = you produced < {MIN_METAL_PRODUCED:.0f} metal in that window (no pct)")
    lines.append("pct = share of usable peers you beat in the metric's direction, ties count half; 0-100, 50 = typical")
    lines.append("blank pct = no usable peer has a value there")
    lines.append("context metrics (no better/worse direction): pct = share of peers below you")
    lines.append(
        "tags = explore's verdict for this metric on your position: [skill NN%] stronger players do "
        "better NN% of mirror pairs; [no signal] / [neutral] / [insufficient] / [contradicts]; "
        "[untested] = no verdict"
    )
    return "\n".join(lines)
