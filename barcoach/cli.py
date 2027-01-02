"""Command-line entry points. `python -m barcoach <command>`.

Exit codes: 0 ok; 1 resolve-user found nothing; 2 configuration error;
3 sync finished but some event fetches failed (see the printed errors);
4 API/network error; 5 API payload shape changed / metric computation failed /
import-raw had failures; 6 match not found / not analysable / nothing to explore /
nothing to trend / nothing to render (nothing computed, no playbooks) / nothing to export (widget) / too little
build-order data; 7 player model not written (malformed markers or write error) or
a playbook is malformed or not UTF-8, or cannot be exported (render, widget), or a config was not installed
(widget --install); 130 interrupted.
"""

from __future__ import annotations

import argparse
import os
import re
import sqlite3
import sys
import time
from dataclasses import replace
from datetime import date
from pathlib import Path

import httpx

from barcoach import __version__
from barcoach.benchmark import MatchBenchmark, benchmark_match, top_findings
from barcoach.buildorder import DEFAULT_LAST as BUILDORDER_LAST
from barcoach.buildorder import DEFAULT_UNTIL_S, FACTIONS, MAX_UNTIL_S, MIN_MINE, OPENINGS, NotEnoughData, run_buildorder
from barcoach.buildorder import render_lua as buildorder_lua
from barcoach.buildorder import render_text as buildorder_text
from barcoach.buildorder import to_json as buildorder_json
from barcoach.compute import METRICS_VERSION, _now_iso, compute_all
from barcoach.config import Config
from barcoach.explore import Signal, rank_findings, render_signals, run_explore, signal_from_row, signals_current
from barcoach.gex import GexClient, GexError, RequestBudgetExceeded
from barcoach.importraw import import_raw
from barcoach.metrics import METRIC_NAMES
from barcoach.milestones import MILESTONE_IDS
from barcoach.playbook import (
    PlaybookError,
    PlaybookReport,
    evaluate,
    load_playbook,
    parse_playbook,
    playbook_path,
    select_variant,
    slug,
)
from barcoach.raw import RawStore
from barcoach.report import Analysis, render_text, to_json
from barcoach.store import SchemaError, Store, normalize_spot
from barcoach.sync import sync
from barcoach.trends import (
    DEFAULT_LAST,
    MIN_MATCHES,
    render_model_section,
    render_trends,
    run_trends,
    update_player_model,
)
from barcoach.trends import to_json as trends_json

MAX_BUDGET = 300  # keeps the spec's "hard per-run ceiling" meaningful even with the flag


def _budget(s: str) -> int:
    n = int(s)
    if not 1 <= n <= MAX_BUDGET:
        raise argparse.ArgumentTypeError(f"must be between 1 and {MAX_BUDGET}")
    return n


def _game_id(s: str) -> str:
    """A full Gex match id; it becomes a URL path and a folder name."""
    if not re.fullmatch(r"[0-9a-f]{32}", s):
        raise argparse.ArgumentTypeError("must be a full match id: 32 characters 0-9 a-f")
    return s


def _limit(s: str) -> int:
    n = int(s)
    if n < 1:
        raise argparse.ArgumentTypeError("must be positive")
    return n


def _positive(s: str) -> int:
    n = int(s)
    if n < 1:
        raise argparse.ArgumentTypeError(f"must be at least 1, got {n}")
    return n


def _until(s: str) -> int:
    """`--until`: whole minutes (`8`) or m:ss (`7:30`), after 0:00 and at most 20:00 -> seconds.

    Strictly `^\\d+$` or `^\\d+:\\d\\d$` -- `int()` alone would also accept
    "+8" or "1_0", and a naive split would accept "1:+5".
    """
    only_minutes = re.fullmatch(r"\d+", s)
    clock = re.fullmatch(r"(\d+):(\d\d)", s)
    if only_minutes:
        v = int(s) * 60
    elif clock:
        sec = int(clock.group(2))
        if not 0 <= sec < 60:
            raise argparse.ArgumentTypeError(f"expected minutes or m:ss, got {s!r}")
        v = int(clock.group(1)) * 60 + sec
    else:
        raise argparse.ArgumentTypeError(f"expected minutes or m:ss, got {s!r}")
    if not 0 < v <= MAX_UNTIL_S:
        raise argparse.ArgumentTypeError(f"must be after 0:00 and at most {MAX_UNTIL_S // 60}:00, got {s!r}")
    return v


def _clock(s: str) -> int:
    """`losses --until`: m:ss -> seconds, with no upper limit."""
    m = re.fullmatch(r"([0-9]{1,4}):([0-5][0-9])", s)
    if not m:
        raise argparse.ArgumentTypeError(f"expected m:ss, got {s!r}")
    return int(m.group(1)) * 60 + int(m.group(2))


# Indirections so tests can swap in a MockTransport and a no-op sleep.
def _transport() -> httpx.BaseTransport | None:
    return None


def _sleep(seconds: float) -> None:
    time.sleep(seconds)


def _client(cfg: Config, budget: int | None = None) -> GexClient:
    cfg.require_contact()
    return GexClient(
        base_url=cfg.base_url,
        user_agent=cfg.user_agent,
        min_interval_s=cfg.min_interval_s,
        request_budget=budget if budget is not None else cfg.request_budget,
        transport=_transport(),
        sleep=_sleep,
    )


def cmd_resolve_user(args: argparse.Namespace) -> int:
    # base_url comes from Config defaults; user_id/data_dir are unused here.
    cfg = Config(user_id=0, data_dir=Path("."), contact=os.environ.get("BARCOACH_CONTACT", "").strip())
    try:
        client_cm = _client(cfg, budget=1)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    with client_cm as client:
        results = client.search_user(args.name)
    if not results:
        print(f"no user matching {args.name!r}")
        return 1
    for r in results:
        prev = r.get("previousName")
        suffix = f"  (previously {prev})" if prev and prev != r.get("username") else ""
        print(f"{r['userID']:>8}  {r.get('username')}{suffix}")
    print("\nset BARCOACH_USER_ID to the id above")
    return 0


def cmd_sync(args: argparse.Namespace) -> int:
    try:
        cfg = Config.from_env(root=Path(args.root) if args.root else None)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2

    raw = RawStore(cfg.raw_dir)
    try:
        client_cm = _client(cfg, budget=args.budget)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    with client_cm as client, Store(cfg.db_path) as store:
        report = sync(cfg, client, raw, store, game_id=args.match)
    print(report.summary())
    if report.matches_seen == 0:
        print("warning: no matches found -- is BARCOACH_USER_ID correct?", file=sys.stderr)
    return 3 if report.errors else 0


def cmd_compute(args: argparse.Namespace) -> int:
    try:
        cfg = Config.from_env(root=Path(args.root) if args.root else None)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2

    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store:
        report = compute_all(raw, store, force=args.force, game_ids=args.game_id or None)
    print(report.summary())
    return 5 if report.failed else 0


def cmd_import_raw(args: argparse.Namespace) -> int:
    try:
        cfg = Config.from_env(root=Path(args.root) if args.root else None)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    raw = RawStore(cfg.raw_dir)
    with Store(cfg.db_path) as store:
        report = import_raw(raw, store)
    print(report.summary())
    return 5 if report.failed else 0


def _stdout_utf8() -> None:
    """Match names and player names can contain characters outside the Windows
    console codepage; widen stdout to UTF-8 where possible. Under pytest,
    capsys's captured stdout already has `reconfigure` and is already UTF-8,
    so this call is a harmless no-op there."""
    try:
        if hasattr(sys.stdout, "reconfigure"):
            sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except (AttributeError, ValueError):
        pass


_ALL_MATCHES = 100000  # personal scale: enough to fetch every match, then prefix-scan in Python


def _resolve_game_id(mine: list[sqlite3.Row], ref: str) -> list[str]:
    """Resolve `ref` to game ids among `mine`, the coached player's matches, newest first.

    'latest' -> a single-element list with the newest match that has
    computed metrics, or [] if none does. Otherwise -> every id that equals
    `ref` or starts with it, except that an exact id match always collapses
    to `[ref]` even if `ref` also happens to prefix another id. Callers
    should treat one element as resolved, more than one as ambiguous, and an
    empty list as no match. A falsy `ref` never resolves.
    """
    if not ref:
        return []
    if ref == "latest":
        for r in mine:
            if r["metrics_version"] is not None:
                return [r["game_id"]]
        return []
    hits = [r["game_id"] for r in mine if r["game_id"] == ref or r["game_id"].startswith(ref)]
    if ref in hits:
        return [ref]
    return hits


def _one_game_id(mine: list[sqlite3.Row], ref: str, player: str | None = None) -> str | None:
    """The single match `ref` names among `mine`, or None after printing why there is none."""
    hits = _resolve_game_id(mine, ref)
    if not hits:
        hint = ("among your matches -- run `matches` to list them" if player is None
                else f"among the stored matches of {player!r} -- fetch it with `sync --match <id>`")
        print(f"no match for {ref!r} {hint}", file=sys.stderr)
        return None
    if len(hits) > 1:
        shown = ", ".join(h[:8] for h in hits[:5])
        whose = "your matches" if player is None else f"the matches of {player!r}"
        print(f"ambiguous prefix {ref!r} matches {len(hits)} of {whose}: {shown}", file=sys.stderr)
        return None
    return hits[0]


def cmd_matches(args: argparse.Namespace) -> int:
    try:
        cfg = Config.from_env(root=Path(args.root) if args.root else None)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    with Store(cfg.db_path) as store:
        rows = store.my_matches(cfg.user_id, limit=args.limit)
    print(f"{'id':8s}  {'date':16s}  {'map':28s}  {'mode':4s}  {'role':5s}  {'spot':12s}  {'res':4s}  metrics")
    for r in rows:
        res = "-" if r["won"] is None else ("win" if r["won"] else "loss")
        met = "yes" if r["metrics_version"] is not None else ("events" if r["events_available"] else "-")
        print(f"{r['game_id'][:8]:8s}  {r['start_time'][:16]:16s}  {r['map'][:28]:28s}  {r['gamemode']:<4d}  {(r['role'] or '-'):5s}  {(r['spot'] or '-')[:12]:12s}  {res:4s}  {met}")
    return 0


def _cohort_order(requested: str | None) -> list[str]:
    """spot first (largest n), then role; a requested cohort goes first and the rest still follow."""
    base = ["spot", "role"]
    if requested is None:
        return base
    return [requested] + [c for c in base if c != requested]


def _try_bench(store: Store, gid: str, user_id: int, cohort: str, notes: list[str]) -> MatchBenchmark | None:
    try:
        return benchmark_match(store, gid, user_id, cohort=cohort, version=METRICS_VERSION)
    except LookupError as e:
        notes.append(str(e))
        return None


def _playbook_for(
    store: Store, cfg: Config, gid: str, map_name: str, spot: str | None, team: int, notes: list[str]
) -> PlaybookReport | None:
    """The evaluated playbook for the user's (map, spot) in this match, or None.

    None when there is no position (`spot`), no file for this (map, spot), or
    the match's metrics are older than milestones need (a note is appended in
    that last case). `PlaybookError` from a malformed file is left to
    propagate -- the caller turns it into exit 6.
    """
    if spot is None:
        return None
    try:
        playbook_path(cfg.playbooks_dir, map_name, spot)
    except ValueError:
        # (map, spot) slugs to empty (e.g. a punctuation-only label) -- data, not a
        # malformed file: no playbook section, not a crash.
        return None
    pb = load_playbook(cfg.playbooks_dir, map_name, spot)
    if pb is None:
        return None
    version = store.metrics_version(gid)
    if version != METRICS_VERSION:
        if version is None:
            notes.append("playbook skipped: this match's metrics are not computed -- run compute")
        else:
            notes.append(
                f"playbook skipped: this match was computed with metrics v{version}, "
                f"milestones need v{METRICS_VERSION} -- run compute"
            )
        return None
    mine = {r["milestone_id"]: r["at_s"] for r in store.milestones(gid, team)}
    variant = select_variant(pb, mine)
    stats = store.milestone_stats(map_name, spot, version=METRICS_VERSION, exclude_user=cfg.user_id,
                                  team_filter=None if variant is None else lambda m: select_variant(pb, m) == variant)
    return PlaybookReport(
        path=pb.path.relative_to(cfg.playbooks_dir.parent).as_posix(),
        results=evaluate(pb, mine, stats, variant),
        levers=pb.levers,
        variant=None if variant is None else variant.name,
        variant_note=None if variant is None else variant.note,
        variant_n=None if variant is None else next((s.n_cohort for s in stats.values()), 0),
    )


def _signals_for(store: Store, map_name: str, spot: str | None, notes: list[str]) -> dict[tuple[int, str], Signal]:
    """explore's verdicts for the user's (map, spot), keyed (checkpoint_s, metric).

    Empty with a note when explore never ran, ran on another metrics version
    or under another metric DIRECTION; empty without a note when the user's position
    is unknown."""
    if not signals_current(store, version=METRICS_VERSION):
        notes.append("metric signals missing or stale -- run explore (or the sync skill)")
        return {}
    if spot is None:
        return {}
    return {(r["checkpoint_s"], r["metric"]): signal_from_row(r) for r in store.metric_signals(map_name, spot)}


def cmd_analyze(args: argparse.Namespace) -> int:
    try:
        cfg = Config.from_env(root=Path(args.root) if args.root else None)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    with Store(cfg.db_path) as store:
        mine = (store.my_matches(cfg.user_id, limit=_ALL_MATCHES) if args.player is None
                else store.matches_by_name(args.player))
        gid = _one_game_id(mine, args.match, args.player)
        if gid is None:
            return 6
        if args.player is not None:
            cfg = replace(cfg, user_id=next(r["user_id"] for r in mine if r["game_id"] == gid))
        m = store.match(gid)
        me = next((p for p in store.players(gid) if p["user_id"] == cfg.user_id), None)
        info = {
            "map": m["map"], "start_time": m["start_time"], "duration_ms": m["duration_ms"],
            "duration_frames": m["duration_frames"],
            "game_version": m["game_version"], "avg_os": m["avg_os"],
            "my_name": me["name"] if me else None, "my_skill": me["skill"] if me else None,
        }
        position = {"start_spot": me["start_spot"] if me else None, "spot": me["spot"] if me else None}
        notes: list[str] = []
        benches: list[tuple[MatchBenchmark, list]] = []
        for c in _cohort_order(args.cohort):
            b = _try_bench(store, gid, cfg.user_id, c, notes)
            if b is None and c == "role":
                fallback = _try_bench(store, gid, cfg.user_id, "all", notes)
                if fallback is not None:
                    # the plain LookupError text ("no role in <game_id> ...") is accurate
                    # but not obviously about a silent scope change; say what happened.
                    notes[-1] = (
                        "role unknown in this match (8:00 share unobservable); "
                        "the in-match comparison is against all other players"
                    )
                b = fallback
            if b is not None and all(x.cohort != b.cohort for x, _ in benches):
                benches.append((b, top_findings(b, k=len(METRIC_NAMES))))
        if not benches:
            print("; ".join(dict.fromkeys(notes)), file=sys.stderr)
            return 6
        b0 = benches[0][0]
        try:
            playbook_report = _playbook_for(store, cfg, gid, m["map"], position["spot"], b0.my_team, notes)
        except PlaybookError as e:
            print(str(e), file=sys.stderr)
            return 6
        signals = _signals_for(store, m["map"], position["spot"], notes)
        benches = [(b, rank_findings(fs, signals)) for b, fs in benches]
        analysis = Analysis(
            game_id=gid, match_info=info, my_team=b0.my_team, my_role=b0.my_role,
            position=position, won=b0.won, cohorts=benches, notes=notes, playbook=playbook_report,
            signals=signals,
        )
    print(to_json(analysis, include_rows=args.rows) if args.json else render_text(analysis))
    return 0


def cmd_losses(args: argparse.Namespace) -> int:
    from barcoach.events import MatchEvents
    from barcoach.losses import find_losses, render_losses

    try:
        cfg = Config.from_env(root=Path(args.root) if args.root else None)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    with Store(cfg.db_path) as store:
        gid = _one_game_id(store.my_matches(cfg.user_id, limit=_ALL_MATCHES), args.match)
        if gid is None:
            return 6
        team = next(p["team_id"] for p in store.players(gid) if p["user_id"] == cfg.user_id)
    raw = RawStore(cfg.raw_dir)
    if not (raw.has(gid, "match") and raw.has_events(gid)):
        print(f"match {gid[:8]} has no events in data/raw -- run `sync`", file=sys.stderr)
        return 6
    print(render_losses(find_losses(MatchEvents.from_raw(raw, gid), team, args.until)))
    return 0


def cmd_explore(args: argparse.Namespace) -> int:
    try:
        cfg = Config.from_env(root=Path(args.root) if args.root else None)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    spot = normalize_spot(args.spot) if args.spot else None
    with Store(cfg.db_path) as store:
        if not store.position_groups(METRICS_VERSION):
            print(f"no matches with a known position computed at metrics v{METRICS_VERSION} -- run compute",
                  file=sys.stderr)
            return 6
        results = run_explore(store, version=METRICS_VERSION, computed_at=_now_iso(), map_name=args.map, spot=spot)
    if not results:
        print("no (map, position) group matches --map / --spot", file=sys.stderr)
        return 6
    print(render_signals(results))
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    """Every playbook with its numbers as one local HTML page (spec playbook-html)."""
    from barcoach.render import (
        PositionView,
        leaders,
        page_title,
        playbook_files,
        position_view,
        render_page,
        split_sections,
    )

    try:
        cfg = Config.from_env(root=Path(args.root) if args.root else None)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    out = Path(args.out) if args.out else cfg.data_dir.parent / "build" / "playbooks.html"
    with Store(cfg.db_path) as store:
        groups = store.position_groups(METRICS_VERSION)
        if not groups:
            print(f"nothing computed at metrics v{METRICS_VERSION} -- run compute", file=sys.stderr)
            return 6
        by_slug: dict[tuple[str, str], tuple[str, str]] = {}
        for map_name, spot in groups:
            try:
                by_slug[(slug(map_name), slug(spot))] = (map_name, spot)
            except ValueError:
                continue                     # a label that slugs to nothing has no playbook file
        views: list[PositionView] = []
        for f in playbook_files(cfg.playbooks_dir):
            try:
                pb = parse_playbook(f.read_text(encoding="utf-8-sig"), f)
            except PlaybookError as e:
                print(str(e), file=sys.stderr)
                return 7
            except UnicodeDecodeError as e:
                print(f"{f}: not UTF-8 (byte {e.start}); save the file as UTF-8", file=sys.stderr)
                return 7
            text = f.read_text(encoding="utf-8-sig")
            rel = f.relative_to(cfg.playbooks_dir.parent).as_posix()
            title = page_title(text, f.stem)
            found = by_slug.get((f.parent.name, f.stem))
            if found is None:
                v = PositionView(map_name=f.parent.name, spot=f.stem, path=rel, title=title,
                                 note="No computed matches on this position, notes only.")
            else:
                v = position_view(store, cfg.user_id, found[0], found[1], pb, version=METRICS_VERSION,
                                  path=rel, title=title)
            v.general_html, v.variant_html = split_sections(text)
            if found is not None:
                v.leaders = leaders(store, cfg.user_id, found[0], found[1])
            views.append(v)
    if not views:
        print(f"no playbooks under {cfg.playbooks_dir}; write your own, see docs/playbooks.md", file=sys.stderr)
        return 6
    views.sort(key=lambda v: (-v.my_n, v.title))
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render_page(views, generated_at=_now_iso()), encoding="utf-8")
    print(out)
    return 0


def cmd_widget(args: argparse.Namespace) -> int:
    """The checklist widget config, generated from the playbooks (no user id, no database)."""
    from barcoach.widget import InstallError, WidgetError, build_config, collect, install_config, write_atomic

    if (args.install is None) != (args.to is None) or (args.accept_changes and not args.install) or (
            args.install and (args.map or args.out)):
        print("--install FILE and --to LIVE go together, with no --map or --out; --accept-changes needs them",
              file=sys.stderr)
        return 2
    if args.install:
        try:
            install_config(Path(args.install), Path(args.to), args.accept_changes)
        except InstallError as e:
            print(str(e), file=sys.stderr)
            return 7
        return 0
    root = Path(args.root) if args.root else Path(__file__).resolve().parent.parent
    out = Path(args.out) if args.out else root / "build" / "barcoach_checklist.lua"
    try:
        entries = collect(root / "playbooks", args.map)
    except (PlaybookError, WidgetError) as e:
        print(str(e), file=sys.stderr)
        return 7
    except ValueError:
        print(f"--map {args.map!r} names no map", file=sys.stderr)
        return 6
    if not entries:
        print(f"no playbook under {root / 'playbooks'} has reminders, build or spots"
              f"{' for ' + args.map if args.map else ''}; see docs/playbooks.md", file=sys.stderr)
        return 6
    try:
        write_atomic(out, build_config(entries))
    except OSError as e:
        print(f"cannot write {out}: {e}", file=sys.stderr)
        return 7
    print(out)
    return 0


def cmd_trends(args: argparse.Namespace) -> int:
    try:
        cfg = Config.from_env(root=Path(args.root) if args.root else None)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    spot = normalize_spot(args.spot) if args.spot else None
    with Store(cfg.db_path) as store:
        if not signals_current(store, version=METRICS_VERSION):
            print("metric signals missing or stale -- run explore (or the sync skill)", file=sys.stderr)
            return 6
        results = run_trends(store, cfg.user_id, version=METRICS_VERSION, last=args.last, map_name=args.map, spot=spot)
    if not results:
        filtered = args.map is not None or spot is not None
        suffix = "for this --map / --spot" if filtered else "-- play more matches on one position"
        print(f"no position with at least {MIN_MATCHES} of your matches at metrics v{METRICS_VERSION} {suffix}",
              file=sys.stderr)
        return 6
    # Only a full, default run owns the generated section: a filtered or custom-window
    # run would otherwise drop the other positions from the file.
    write = args.map is None and spot is None and args.last == DEFAULT_LAST
    if write:
        section = render_model_section(results, generated_at=_now_iso(), version=METRICS_VERSION)
        try:
            update_player_model(cfg.player_model_path, section)
        except (OSError, ValueError) as e:
            print(f"player model not written: {e}", file=sys.stderr)
            return 7
    if args.json:
        print(trends_json(results, player_model=str(cfg.player_model_path) if write else None))
    else:
        print(render_trends(results))
        print(f"\nplayer model: {'updated ' + str(cfg.player_model_path) if write else 'not written (filtered or custom --last)'}")
    return 0


def cmd_buildorder(args: argparse.Namespace) -> int:
    try:
        cfg = Config.from_env(root=Path(args.root) if args.root else None)
    except RuntimeError as e:
        print(str(e), file=sys.stderr)
        return 2
    spot = normalize_spot(args.spot)
    if spot is None:
        print("the position label is blank", file=sys.stderr)
        return 2
    with Store(cfg.db_path) as store:
        map_name = args.map
        if map_name is None:
            maps = [m for m, s, _ in store.my_positions(cfg.user_id, version=METRICS_VERSION, min_matches=MIN_MINE)
                    if s == spot]
            if not maps:
                print(f"no map with at least {MIN_MINE} of your matches on {spot} at metrics v{METRICS_VERSION}"
                      " -- pass --map or play more there", file=sys.stderr)
                return 6
            if len(maps) > 1:
                print(f"{spot}: at least {MIN_MINE} of your matches on several maps -- pass --map with one of:",
                      file=sys.stderr)
                for m in maps:
                    print(f"  {m}", file=sys.stderr)
                return 6
            (map_name,) = maps
        try:
            bo = run_buildorder(store, RawStore(cfg.raw_dir), cfg.user_id, map_name, spot, version=METRICS_VERSION,
                                until_s=args.until, need=args.need, faction=args.faction, opening=args.opening,
                                last=args.last)
        except NotEnoughData as e:
            print(str(e), file=sys.stderr)
            return 6
    if args.lua:
        print(buildorder_lua(bo, today=date.today().isoformat()))
    else:
        print(buildorder_json(bo) if args.json else buildorder_text(bo))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="barcoach")
    p.add_argument("--version", action="version", version=f"barcoach {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    ru = sub.add_parser("resolve-user", help="look up a BAR user id by name")
    ru.add_argument("name")
    ru.set_defaults(func=cmd_resolve_user)

    sy = sub.add_parser("sync", help="fetch your matches and events from Gex")
    sy.add_argument("--root", help="repo root (defaults to this checkout)")
    sy.add_argument("--budget", type=_budget, default=None, help="max requests this run")
    sy.add_argument("--match", type=_game_id, metavar="ID",
                    help="fetch only this match, also one you did not play (the id from its Gex page address)")
    sy.set_defaults(func=cmd_sync)

    co = sub.add_parser("compute", help="compute metrics and roles for synced matches")
    co.add_argument("--root", help="repo root (defaults to this checkout)")
    co.add_argument("--force", action="store_true", help="recompute even if the metrics version is current")
    co.add_argument("--game-id", action="append", help="limit to this match id (repeatable)")
    co.set_defaults(func=cmd_compute)

    ir = sub.add_parser("import-raw", help="rebuild the database from data/raw (offline, idempotent)")
    ir.add_argument("--root", help="repo root (defaults to this checkout)")
    ir.set_defaults(func=cmd_import_raw)

    ma = sub.add_parser("matches", help="list your matches, newest first")
    ma.add_argument("--root", help="repo root (defaults to this checkout)")
    ma.add_argument("--limit", type=_limit, default=20)
    ma.set_defaults(func=cmd_matches)

    an = sub.add_parser("analyze", help="benchmark one of your matches against same-position and same-role peers")
    an.add_argument("match", nargs="?", default="latest", help="game id, unique id prefix, or 'latest' (default)")
    an.add_argument("--root", help="repo root (defaults to this checkout)")
    an.add_argument(
        "--cohort", choices=("spot", "role", "all"), default=None,
        help="which cohort to lead with: spot (same position and map across your history; default when known), "
        "role (same role in this match), all (everyone else in this match). The others are still computed.",
    )
    an.add_argument("--player", metavar="NAME", help="coach this player instead of you (exact name, case-insensitive)")
    an.add_argument("--json", action="store_true", help="machine-readable output for the analyze skill")
    an.add_argument("--rows", action="store_true", help="include per-metric rows in --json (large)")
    an.set_defaults(func=cmd_analyze)

    ls = sub.add_parser("losses", help="what destroyed your structures and constructors in one match, and when (reads data/raw)")
    ls.add_argument("match", nargs="?", default="latest", help="game id, unique id prefix, or 'latest' (default)")
    ls.add_argument("--root", help="repo root (defaults to this checkout)")
    ls.add_argument("--until", type=_clock, help="leave out losses after this time (m:ss)")
    ls.set_defaults(func=cmd_losses)

    ex = sub.add_parser("explore", help="which metrics track skill on each map position (mirror pairs); stores the verdicts")
    ex.add_argument("--root", help="repo root (defaults to this checkout)")
    ex.add_argument("--map", help="only this map (exact name, e.g. 'Supreme Isthmus v2.1')")
    ex.add_argument("--spot", help="only this position label (case-insensitive, e.g. geo)")
    ex.set_defaults(func=cmd_explore)

    tr = sub.add_parser("trends", help="your recurring weaknesses and strengths per position; updates state/player-model.md")
    tr.add_argument("--root", help="repo root (defaults to this checkout)")
    tr.add_argument("--map", help="only this map (exact name); does not write the player model")
    tr.add_argument("--spot", help="only this position label (case-insensitive); does not write the player model")
    tr.add_argument("--last", type=_positive, default=DEFAULT_LAST,
                    help=f"window: your last N matches per position (default {DEFAULT_LAST}; "
                         "other values do not write the player model)")
    tr.add_argument("--json", action="store_true", help="machine-readable output for the trends skill")
    tr.set_defaults(func=cmd_trends)

    rd = sub.add_parser("render", help="every playbook with its numbers as one local HTML page (build/playbooks.html)")
    rd.add_argument("--root", help="repo root (defaults to this checkout)")
    rd.add_argument("--out", help="output file (default: build/playbooks.html under the repo root)")
    rd.set_defaults(func=cmd_render)

    wd = sub.add_parser("widget", help="the checklist widget config, generated from the playbooks (build/barcoach_checklist.lua)")
    wd.add_argument("--root", help="repo root (defaults to this checkout)")
    wd.add_argument("--map", help="export this map only: the in-game map name or the playbook folder slug")
    wd.add_argument("--out", help="output file, replaced whole (default: build/barcoach_checklist.lua under the repo root)")
    wd.add_argument("--install", metavar="FILE", help="install this generated config at --to, after a backup and a comparison")
    wd.add_argument("--to", metavar="LIVE", help="the live config in your BAR data folder, used only with --install")
    wd.add_argument("--accept-changes", action="store_true",
                    help="with --install: go on although a list, spot, reminder or build step of the live config is lost")
    wd.set_defaults(func=cmd_widget)

    bd = sub.add_parser("buildorder", help="your opening build order against the top quartile on one position (reads data/raw)")
    bd.add_argument("spot", help="position label (case-insensitive, e.g. geo)")
    bd.add_argument("--root", help="repo root (defaults to this checkout)")
    bd.add_argument("--map", help="exact map name; default: the only map where you have enough matches on this position")
    bd.add_argument("--until", type=_until, default=DEFAULT_UNTIL_S,
                    help="horizon: minutes or m:ss (default 8:00, at most 20:00)")
    bd.add_argument("--need", choices=MILESTONE_IDS, help="keep only top-quartile teams that reached this milestone")
    bd.add_argument("--faction", choices=FACTIONS, help="default: the faction you played most on this position")
    bd.add_argument("--opening", choices=sorted(OPENINGS),
                    help="keep only teams whose first factory is a Vehicle Plant (veh) or a Bot Lab (bots)")
    bd.add_argument("--last", type=_positive, default=BUILDORDER_LAST,
                    help=f"your last N matches on the position (default {BUILDORDER_LAST})")
    out = bd.add_mutually_exclusive_group()
    out.add_argument("--json", action="store_true", help="machine-readable output for the buildorder skill")
    out.add_argument("--lua", action="store_true", help="a draft build block for the checklist widget config")
    bd.set_defaults(func=cmd_buildorder)
    return p


def main(argv: list[str] | None = None) -> int:
    _stdout_utf8()
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except (GexError, RequestBudgetExceeded) as e:
        print(f"error: {e}", file=sys.stderr)
        return 4
    except SchemaError as e:
        print(f"schema error: {e}", file=sys.stderr)
        return 5
    except KeyboardInterrupt:
        print("interrupted -- progress so far is saved; re-run to continue", file=sys.stderr)
        return 130
