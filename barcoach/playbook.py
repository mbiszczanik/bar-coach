"""Position playbooks: the build line a map position is expected to play.

A playbook is `playbooks/<map-slug>/<spot-slug>.md`: prose for humans, then one
fenced ```yaml block with a list of milestones. The block is parsed by a tiny
stdlib parser for exactly this shape -- no PyYAML:

    milestones:
      - id: t1_geo          # required, one of milestones.MILESTONE_IDS
        stage: open         # optional; same stage = order free; default: the id
        target_s: 240       # optional rule; otherwise the target comes from data
        note: free text     # optional
        optional: true      # optional; not reaching it is "skipped", not "missed"
        variant: eco        # optional; comma list of variant names, default: every variant
    variants:               # optional section: the lines this position can play
      - name: self-tech     # required, unique
        when: t2_lab        # optional comma list: all must be reached
        unless: t2_con_received   # optional comma list: all must be absent
        note: free text     # optional
      - name: eco           # exactly one variant without when/unless: the default, listed last

Three optional top-level keys feed the checklist widget (`barcoach widget`),
before or after the sections above, plus `map`, which `spots` needs:

    map: Example Map v1.0   # exact in-game map name
    spots:                  # list of x, z
    reminders:              # list of at (m:ss), text
    build:                  # arm/cor/leg lists of unit, count, by;
                            # or veh/bots openings holding such faction lists

A comment starts at " #" (space, hash) even inside a quoted value, so a note
cannot contain one -- an unclosed quote is a PlaybookError. Anything else
malformed is also a PlaybookError that names the file and, where the parser
can pin one down, the line (an error about a value on an item's own start
line is worded "item at line N", since the offending key may sit on a later
line of that same item). Files are read as UTF-8 (a leading BOM is
tolerated). A scalar value may be wrapped in one matching pair of `"` or `'`,
which is stripped before use. Items of one stage must be listed together --
the parser rejects a stage reused after the file has already moved on to a
different one. Evaluation rules: spec 3b section 4; variants: spec
playbook-variants sections 3-4.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field
from pathlib import Path

from barcoach.milestones import MILESTONE_IDS
from barcoach.store import MilestoneStat

ALLOWED_KEYS = frozenset({"id", "stage", "target_s", "note", "optional", "variant"})
VARIANT_KEYS = frozenset({"name", "when", "unless", "note"})
DATA_TARGET_MIN_N = 5   # fewer top-cohort teams than this reached the milestone -> no data target
STATUSES = frozenset({"on time", "late", "hit", "missed", "skipped"})   # MilestoneResult.status vocabulary


WIDGET_KEYS = ("map", "spots", "reminders", "build")
FACTION_KEYS = ("arm", "cor", "leg")
OPENING_KEYS = ("veh", "bots")
CLOCK_RE = re.compile(r"\d{1,3}:[0-5]\d")


class PlaybookError(ValueError):
    """A playbook file is malformed."""


@dataclass(frozen=True)
class PlaybookItem:
    id: str
    stage: str
    target_s: float | None = None
    note: str | None = None
    optional: bool = False
    variants: tuple[str, ...] = ()     # empty = shared by every variant


@dataclass(frozen=True)
class Variant:
    name: str
    when: tuple[str, ...] = ()         # milestone ids that must all be reached
    unless: tuple[str, ...] = ()       # milestone ids that must all be absent
    note: str | None = None

    def matches(self, reached) -> bool:
        return all(m in reached for m in self.when) and not any(m in reached for m in self.unless)


@dataclass(frozen=True)
class Playbook:
    path: Path
    items: tuple[PlaybookItem, ...]
    variants: tuple[Variant, ...] = ()
    map_name: str | None = None
    spots: tuple[tuple[float, float], ...] = ()
    reminders: tuple[tuple[str, str], ...] = ()      # (at, text)
    build: dict | None = None    # faction -> ((unit, count, by), ...), or opening -> such a dict


def select_variant(pb: Playbook, reached) -> Variant | None:
    """The first variant whose `when`/`unless` match `reached` (milestone ids); the
    default always matches. None for a playbook without variants.

    To ask "did this team play variant v", compare `select_variant(pb, m) == v`,
    not `v.matches(m)`: the default matches every team."""
    return next((v for v in pb.variants if v.matches(reached)), None)


def variant_items(pb: Playbook, variant: Variant | None) -> tuple[PlaybookItem, ...]:
    """The line of `variant`: shared items and the variant's own, in file order."""
    if variant is None:
        return pb.items
    return tuple(i for i in pb.items if not i.variants or variant.name in i.variants)


def slug(s: str) -> str:
    result = re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")
    if not result:
        raise ValueError(f"slug of {s!r} is empty")
    return result


def playbook_path(root: Path, map_name: str, spot: str) -> Path:
    return root / slug(map_name) / f"{slug(spot)}.md"


def load_playbook(root: Path, map_name: str, spot: str) -> Playbook | None:
    path = playbook_path(root, map_name, spot)
    if not path.exists():
        return None
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as e:
        raise PlaybookError(f"{path}: not UTF-8 (byte {e.start}); save the file as UTF-8") from None
    return parse_playbook(text, path)


def _unquote(value: str, err) -> str:
    """Strip one matching pair of surrounding quotes from a scalar value.

    A value that opens a quote but never closes it -- typically because
    ' #' cut the rest of the line as a comment before the closing quote --
    is a PlaybookError, not a silently-kept literal quote character.
    """
    if not value or value[0] not in "\"'":
        return value
    q = value[0]
    if len(value) < 2 or value[-1] != q:
        raise err("unterminated quote -- ' #' starts a comment even inside quotes")
    return value[1:-1]


def parse_playbook(text: str, path: Path) -> Playbook:
    def err(msg: str, lineno: int | None = None) -> PlaybookError:
        where = f"{path}" if lineno is None else f"{path}, line {lineno}"
        return PlaybookError(f"{where}: {msg}")

    def item_err(msg: str, lineno: int) -> PlaybookError:
        # For a value error attributed to the item's start line: the offending
        # key may actually sit on a later line of that same item, so the
        # message must not claim the key itself is on `lineno`.
        return PlaybookError(f"{path}, item at line {lineno}: {msg}")

    lines = text.splitlines()
    opens = [i for i, l in enumerate(lines) if l.strip() == "```yaml"]
    if len(opens) != 1:
        if not opens:
            raise err(
                "expected exactly one ```yaml block, found 0; "
                "the block must open with a line that is exactly ```yaml"
            )
        raise err(
            f"expected exactly one ```yaml block, found {len(opens)} "
            f"(lines {', '.join(str(i + 1) for i in opens)})"
        )
    start = opens[0]
    end = next((i for i in range(start + 1, len(lines)) if lines[i].strip() == "```"), None)
    if end is None:
        raise err("```yaml block is not closed", start + 1)

    raw_items: list[tuple[int, dict[str, str]]] = []
    raw_variants: list[tuple[int, dict[str, str]]] = []
    section: str | None = None          # None (before the header) | "milestones" | "variants"
    header_line: int | None = None
    variants_line: int | None = None
    header_indent = 0
    current: dict[str, str] | None = None
    # The widget's keys: name -> (line, scalar value, the lines under it).
    widget: dict[str, tuple[int, str, list[tuple[int, int, str]]]] = {}
    under: list[tuple[int, int, str]] | None = None
    base: int | None = None
    for i in range(start + 1, end):
        lineno = i + 1
        body = lines[i].split(" #", 1)[0].rstrip()
        if not body.strip() or body.lstrip().startswith("#"):
            continue
        indent = len(body) - len(body.lstrip())
        base = indent if base is None else base
        key, _, value = body.strip().partition(":")
        if indent <= base and key in WIDGET_KEYS:
            if key in widget:
                raise err(f"duplicate key {key!r}", lineno)
            under = []
            widget[key] = (lineno, value.strip(), under)
            continue
        if under is not None:
            if indent > base or body.lstrip().startswith("- "):
                under.append((lineno, indent, body.strip()))
                continue
            under = None
        if section is None:
            if body.strip() != "milestones:":
                raise err("expected 'milestones:'", lineno)
            section, header_line = "milestones", lineno
            header_indent = len(body) - len(body.lstrip())
            continue
        stripped = body.lstrip()
        indented = body[:1].isspace()
        # `variants:` sits at the same indentation as `milestones:` (a block may be indented as a whole)
        if section == "milestones" and stripped == "variants:" and len(body) - len(stripped) == header_indent:
            section, variants_line, current = "variants", lineno, None
            continue
        target, keys, first = (
            (raw_items, ALLOWED_KEYS, "id") if section == "milestones" else (raw_variants, VARIANT_KEYS, "name")
        )
        if stripped.startswith("- "):
            current = {}
            target.append((lineno, current))
            stripped = stripped[2:].strip()
        elif current is None or not indented:
            raise err(f"expected '- {first}: ...' or an indented 'key: value'", lineno)
        key, sep, value = stripped.partition(":")
        key, value = key.strip(), _unquote(value.strip(), lambda m, lineno=lineno: err(m, lineno))
        if not sep or not key:
            raise err("expected 'key: value'", lineno)
        if key not in keys:
            raise err(f"unknown key {key!r} (allowed: {', '.join(sorted(keys))})", lineno)
        if key in current:
            raise err(f"duplicate key {key!r}", lineno)
        current[key] = value
    if section is None or not raw_items:
        raise err("no milestones listed", header_line or start + 1)
    if section == "variants" and not raw_variants:
        raise err("no variants listed", variants_line)

    def id_list(raw: dict[str, str], key: str, lineno: int) -> tuple[str, ...]:
        if key not in raw:
            return ()
        parts = tuple(p.strip() for p in raw[key].split(","))
        if any(not p for p in parts):
            raise item_err(f"{key} has an empty entry", lineno)
        for p in parts:
            if p not in MILESTONE_IDS:
                raise item_err(f"{key}: unknown milestone {p!r} (known: {', '.join(MILESTONE_IDS)})", lineno)
        return parts

    defaults = [lineno for lineno, raw in raw_variants if "when" not in raw and "unless" not in raw]
    if len(defaults) > 1:
        raise item_err(f"a second default variant (no when/unless; the first is at line {defaults[0]}) "
                       f"-- exactly one default", defaults[1])
    variants: list[Variant] = []
    variant_line: dict[str, int] = {}
    for n, (lineno, raw) in enumerate(raw_variants):
        name = raw.get("name")
        if not name:
            raise item_err("variant is missing 'name'", lineno)
        if "," in name:
            raise item_err(f"variant name {name!r} contains ',' -- items list variants separated by commas", lineno)
        if name in variant_line:
            raise err(f"duplicate variant {name!r} (first at line {variant_line[name]})", lineno)
        variant_line[name] = lineno
        v = Variant(name=name, when=id_list(raw, "when", lineno), unless=id_list(raw, "unless", lineno),
                    note=raw.get("note") or None)
        if not v.when and not v.unless:
            if n != len(raw_variants) - 1:
                raise item_err(f"default variant {name!r} (no when/unless) must be listed last", lineno)
        variants.append(v)
    if variants and (variants[-1].when or variants[-1].unless):
        raise err("no default variant: the last variant must have neither when nor unless", variants_line)

    items: list[PlaybookItem] = []
    seen: set[str] = set()
    stage_first_line: dict[str, int] = {}
    prev_stage: str | None = None
    for lineno, raw in raw_items:
        mid = raw.get("id")
        if not mid:
            raise err("item is missing 'id'", lineno)
        if mid not in MILESTONE_IDS:
            raise err(f"unknown milestone {mid!r} (known: {', '.join(MILESTONE_IDS)})", lineno)
        if mid in seen:
            raise err(f"duplicate milestone {mid!r}", lineno)
        seen.add(mid)
        target = None
        if "target_s" in raw:
            try:
                t = float(raw["target_s"])
            except ValueError:
                raise item_err(f"target_s must be a number of seconds, got {raw['target_s']!r}", lineno) from None
            if not math.isfinite(t) or t < 0:
                raise item_err("target_s must be a finite, non-negative number of seconds", lineno)
            target = t
        optional_raw = raw.get("optional", "false").lower()
        if optional_raw not in ("true", "false"):
            raise item_err(f"optional must be true or false, got {raw['optional']!r}", lineno)
        raw_stage = raw.get("stage")
        if raw_stage == "":
            raise item_err("stage is empty (remove the line to default to the id)", lineno)
        stage = raw_stage or mid
        if stage in stage_first_line and stage != prev_stage:
            raise err(
                f"stage {stage!r} (first used at line {stage_first_line[stage]}) reappears after "
                f"stage {prev_stage!r} (line {stage_first_line[prev_stage]}); "
                f"items of one stage must be listed together",
                lineno,
            )
        if stage not in stage_first_line:
            stage_first_line[stage] = lineno
        prev_stage = stage
        item_variants: tuple[str, ...] = ()
        if "variant" in raw:
            if not variants:
                raise item_err("'variant' needs a variants section -- there is no 'variants:' in this block", lineno)
            item_variants = tuple(p.strip() for p in raw["variant"].split(","))
            for name in item_variants:
                if name not in variant_line:
                    raise item_err(f"unknown variant {name!r} (known: {', '.join(variant_line)})", lineno)
        items.append(PlaybookItem(
            id=mid, stage=stage, target_s=target,
            note=raw.get("note") or None, optional=optional_raw == "true", variants=item_variants,
        ))
    pb = Playbook(path=path, items=tuple(items), variants=tuple(variants), **_widget_keys(widget, err))
    for v in pb.variants:
        if not variant_items(pb, v):
            raise item_err(f"variant {v.name!r} has no milestones (no shared item and none listing it)",
                           variant_line[v.name])
    return pb


def _entries(rows, keys: tuple[str, ...], err, lineno: int) -> list[tuple[int, dict[str, str]]]:
    """A list of flat mappings, each holding exactly `keys`."""
    out: list[tuple[int, dict[str, str]]] = []
    for n, indent, text in rows:
        if text.startswith("- "):
            out.append((n, {}))
            text = text[2:].strip()
        elif not out or indent <= rows[0][1]:
            raise err(f"expected '- {keys[0]}: ...' or an indented 'key: value'", n)
        key, sep, value = text.partition(":")
        key = key.strip()
        if not sep or key not in keys:
            raise err(f"unknown key {key!r} (allowed: {', '.join(keys)})", n)
        if key in out[-1][1]:
            raise err(f"duplicate key {key!r}", n)
        out[-1][1][key] = _unquote(value.strip(), lambda m, n=n: err(m, n))
    if not out:
        raise err("no entries listed", lineno)
    for n, entry in out:
        for key in keys:
            if key not in entry:
                raise err(f"the entry is missing {key!r}", n)
    return out


def _blocks(rows, allowed: tuple[str, ...], err, lineno: int) -> list[tuple[int, str, list]]:
    """`key:` lines and the lines under each."""
    out: list[tuple[int, str, list]] = []
    for n, indent, text in rows:
        if indent > rows[0][1] or text.startswith("- "):
            if not out:
                raise err("expected 'key:'", n)
            out[-1][2].append((n, indent, text))
            continue
        key, sep, value = text.partition(":")
        key = key.strip()
        if not sep or value.strip() or key not in allowed:
            raise err(f"unknown key {key!r} (allowed: {', '.join(k + ':' for k in allowed)})", n)
        if any(key == k for _, k, _ in out):
            raise err(f"duplicate key {key!r}", n)
        out.append((n, key, []))
    if not out:
        raise err("no entries listed", lineno)
    return out


def _steps(rows, faction: str, err, lineno: int) -> tuple[tuple[str, int, str], ...]:
    out = []
    for n, e in _entries(rows, ("unit", "count", "by"), err, lineno):
        if not re.fullmatch(r"[a-z0-9_]+", e["unit"]) or not e["unit"].startswith(faction):
            raise err(f"unit {e['unit']!r} does not start with {faction!r} or is not a unit name", n)
        if not re.fullmatch(r"[1-9]\d{0,3}", e["count"]):
            raise err(f"count must be a positive integer, got {e['count']!r}", n)
        if not CLOCK_RE.fullmatch(e["by"]):
            raise err(f"by must be m:ss, got {e['by']!r}", n)
        out.append((e["unit"], int(e["count"]), e["by"]))
    return tuple(out)


def _widget_keys(widget: dict, err) -> dict:
    """The `Playbook` fields from the widget's top-level keys."""
    out: dict = {}
    for key, (lineno, value, rows) in widget.items():
        if key == "map":
            name = _unquote(value, lambda m, n=lineno: err(m, n))
            if not name or rows:
                raise err("map is empty or has lines under it; write 'map: <in-game map name>'", lineno)
            out["map_name"] = name
            continue
        if value:
            raise err(f"{key!r} takes the lines under it, not a value", lineno)
        if key == "spots":
            spots = []
            for n, e in _entries(rows, ("x", "z"), err, lineno):
                for axis in ("x", "z"):
                    if not re.fullmatch(r"\d+(\.\d+)?", e[axis]) or not math.isfinite(float(e[axis])):
                        raise err(f"{axis} must be a finite, non-negative number, got {e[axis]!r}", n)
                spots.append((float(e["x"]), float(e["z"])))
            out["spots"] = tuple(spots)
        elif key == "reminders":
            reminders = []
            for n, e in _entries(rows, ("at", "text"), err, lineno):
                if not CLOCK_RE.fullmatch(e["at"]):
                    raise err(f"at must be m:ss, got {e['at']!r}", n)
                if not e["text"].strip():
                    raise err("text is empty", n)
                reminders.append((e["at"], e["text"]))
            out["reminders"] = tuple(reminders)
        else:
            blocks = _blocks(rows, FACTION_KEYS + OPENING_KEYS, err, lineno)
            openings = [k for _, k, _ in blocks if k in OPENING_KEYS]
            if openings and len(openings) != len(blocks):
                raise err("build mixes openings (veh, bots) and faction blocks (arm, cor, leg)", lineno)
            if openings:
                out["build"] = {
                    k: {f: _steps(r, f, err, m) for m, f, r in _blocks(under, FACTION_KEYS, err, n)}
                    for n, k, under in blocks
                }
            else:
                out["build"] = {f: _steps(under, f, err, n) for n, f, under in blocks}
    return out


@dataclass(frozen=True)
class MilestoneResult:
    id: str
    stage: str
    at_s: float | None            # when the user reached it; None = not reached
    target_s: float | None
    target_source: str | None     # "rule" (from the file) | "data" (history median) | None
    target_n: int | None          # top-cohort n_hit, when a stat exists and there is no rule target
    hit_rate: float | None        # share of the top cohort that reached it, when known
    status: str                   # "on time" | "late" | "hit" (no target) | "missed" | "skipped" (optional)
    ahead_of: tuple[str, ...]     # earlier-stage milestones the user reached *after* this one (out of order)
    note: str | None
    optional: bool


@dataclass
class PlaybookReport:
    path: str                     # repo-relative, forward slashes
    results: list[MilestoneResult] = field(default_factory=list)
    variant: str | None = None    # the line the user played, when the playbook has variants
    variant_note: str | None = None
    variant_n: int | None = None  # top-quartile teams on that line (the data targets' cohort)


def evaluate(
    pb: Playbook, mine: dict[str, float], stats: dict[str, MilestoneStat], variant: Variant | None = None
) -> list[MilestoneResult]:
    """Grade `mine` against `variant`'s line (the whole playbook when None)."""
    line = variant_items(pb, variant)
    rank: dict[str, int] = {}
    for it in line:
        rank.setdefault(it.stage, len(rank))
    out: list[MilestoneResult] = []
    for it in line:
        at = mine.get(it.id)
        st = stats.get(it.id)
        rate = (st.n_hit / st.n_cohort) if st is not None and st.n_cohort else None
        if it.target_s is not None:
            target, source, n = it.target_s, "rule", None
        elif st is not None and st.median_s is not None and st.n_hit >= DATA_TARGET_MIN_N:
            target, source, n = st.median_s, "data", st.n_hit
        else:
            target, source, n = None, None, (st.n_hit if st is not None else None)
        if at is None:
            status = "skipped" if it.optional else "missed"
        elif target is None:
            status = "hit"
        else:
            status = "on time" if at <= target else "late"
        # Optional steps (choices, plays) are graded by their target, not their
        # place in the line: they are never out of order, nor make another so.
        ahead = () if at is None or it.optional else tuple(
            o.id for o in line
            if not o.optional and rank[o.stage] < rank[it.stage] and mine.get(o.id) is not None and mine[o.id] > at
        )
        out.append(MilestoneResult(
            id=it.id, stage=it.stage, at_s=at, target_s=target, target_source=source,
            target_n=n, hit_rate=rate, status=status, ahead_of=ahead, note=it.note, optional=it.optional,
        ))
    return out
