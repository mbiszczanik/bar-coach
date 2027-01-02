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
    levers:                 # optional section: what to change when a constraint binds
      - constraint: build_power   # required, one of constraints.CANDIDATES
        do: free text             # required

Besides these sections the block may hold four top-level keys that feed
the `widget` command (stdlib parser, same shape rules; see docs/playbooks.md):

    map: Supreme Isthmus v2.1     # exact in-game map name; required when `spots` is present
    spots:                        # start positions of this spot
      - x: 1000
        z: 2000
    reminders:
      - at: "6:30"                # m:ss
        text: 4 T2 extractors
        faction: arm          # optional: arm, cor or leg; default: every faction
    build:                        # faction blocks, or veh/bots openings holding faction blocks
      arm:
        - unit: armnanotc         # starts with its faction key (arm, cor, leg)
          count: 5                # positive integer
          by: "4:50"              # m:ss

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

from barcoach.constraints import CANDIDATES
from barcoach.milestones import MILESTONE_IDS
from barcoach.store import MilestoneStat

LEVER_KEYS = frozenset({"constraint", "do"})
ALLOWED_KEYS = frozenset({"id", "stage", "target_s", "note", "optional", "variant"})
VARIANT_KEYS = frozenset({"name", "when", "unless", "note"})
DATA_TARGET_MIN_N = 5   # fewer top-cohort teams than this reached the milestone -> no data target
TOP_KEYS = frozenset({"milestones", "variants", "levers", "map", "alternative_to", "spots", "reminders", "build"})
SPOT_KEYS = frozenset({"x", "z"})
REMINDER_KEYS = frozenset({"at", "text", "faction"})
STEP_KEYS = frozenset({"unit", "count", "by"})
FACTIONS = ("arm", "cor", "leg")
OPENINGS = ("veh", "bots")
CLOCK_RE = re.compile(r"[0-9]{1,2}:[0-5][0-9]")
STATUSES = frozenset({"on time", "late", "hit", "missed", "skipped"})   # MilestoneResult.status vocabulary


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
class Lever:
    constraint: str     # one of constraints.CANDIDATES
    do: str


@dataclass(frozen=True)
class Reminder:
    at: str
    text: str
    faction: str | None = None     # one of FACTIONS; None = every faction


@dataclass(frozen=True)
class BuildStep:
    unit: str
    count: int
    by: str


@dataclass(frozen=True)
class Build:
    """Either faction blocks (`plain`) or opening variants (`openings`); never both."""
    plain: dict[str, tuple[BuildStep, ...]] = field(default_factory=dict)
    openings: dict[str, dict[str, tuple[BuildStep, ...]]] = field(default_factory=dict)


@dataclass(frozen=True)
class Playbook:
    path: Path
    items: tuple[PlaybookItem, ...]
    variants: tuple[Variant, ...] = ()
    levers: tuple[Lever, ...] = ()
    map_name: str | None = None
    alternative_to: str | None = None
    spots: tuple[tuple[float, float], ...] = ()
    reminders: tuple[Reminder, ...] = ()
    build: Build | None = None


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
    return load_text_playbook(path)


def load_text_playbook(path: Path) -> Playbook:
    """Read and parse one playbook file; PlaybookError for malformed content or a non-UTF-8 file."""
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
    raw_levers: list[tuple[int, dict[str, str]]] = []
    extra: dict[str, list[tuple[int, int, str]]] = {"spots": [], "reminders": [], "build": []}
    top_line: dict[str, int] = {}
    map_name: str | None = None
    alternative_to: str | None = None
    section: str | None = None          # None (before the first key) | one of TOP_KEYS
    header_line: int | None = None
    variants_line: int | None = None
    levers_line: int | None = None
    header_indent: int | None = None
    current: dict[str, str] | None = None
    for i in range(start + 1, end):
        lineno = i + 1
        body = lines[i].split(" #", 1)[0].rstrip()
        if not body.strip() or body.lstrip().startswith("#"):
            continue
        stripped = body.lstrip()
        indent = len(body) - len(stripped)
        if header_indent is None:
            header_indent = indent
        # Top-level keys sit at the indentation of the first key (a block may be indented as a whole).
        key, sep, value = stripped.partition(":")
        key = key.strip()
        if (indent == header_indent and not stripped.startswith("- ") and sep and key in TOP_KEYS
                and (key not in ("variants", "levers") or "milestones" in top_line)
                and not (key == "milestones" and key in top_line)):
            if key in top_line or (key == "variants" and "levers" in top_line):
                raise err(f"unexpected '{key}:' here (order: milestones, variants, levers; each key once)", lineno)
            value = _unquote(value.strip(), lambda m, lineno=lineno: err(m, lineno))
            if key == "map":
                if not value:
                    raise err("map needs the in-game map name after the colon", lineno)
                map_name = value
            elif key == "alternative_to":
                if not value:
                    raise err("alternative_to needs the other playbook's file name without .md", lineno)
                alternative_to = value
            elif value:
                raise err(f"{key}: nothing may follow the colon", lineno)
            section, current = key, None
            top_line[key] = lineno
            if key == "milestones":
                header_line = lineno
            elif key == "variants":
                variants_line = lineno
            elif key == "levers":
                levers_line = lineno
            continue
        if section is None:
            raise err("expected 'milestones:'", lineno)
        if section in ("map", "alternative_to"):
            raise err(f"unexpected line after '{section}:'", lineno)
        if section in extra:
            if indent <= header_indent and not stripped.startswith("- "):
                raise err(f"unknown key {key!r} (allowed: {', '.join(sorted(TOP_KEYS))})", lineno)
            extra[section].append((lineno, indent, stripped))
            continue
        target, keys, first = {
            "milestones": (raw_items, ALLOWED_KEYS, "id"),
            "variants": (raw_variants, VARIANT_KEYS, "name"),
            "levers": (raw_levers, LEVER_KEYS, "constraint"),
        }[section]
        indented = body[:1].isspace()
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
    if "milestones" not in top_line or not raw_items:
        raise err("no milestones listed", header_line or start + 1)
    if variants_line is not None and not raw_variants:
        raise err("no variants listed", variants_line)
    if levers_line is not None and not raw_levers:
        raise err("no levers listed", levers_line)
    levers: list[Lever] = []
    for lineno, raw in raw_levers:
        constraint = raw.get("constraint")
        if constraint not in CANDIDATES:
            raise item_err(
                f"lever constraint {constraint!r} is not one of {', '.join(CANDIDATES)}"
                if constraint else "lever is missing 'constraint'", lineno)
        if not raw.get("do"):
            raise item_err("lever is missing 'do'", lineno)
        levers.append(Lever(constraint=constraint, do=raw["do"]))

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
    pb = Playbook(
        path=path, items=tuple(items), variants=tuple(variants), levers=tuple(levers), map_name=map_name,
        alternative_to=alternative_to,
        spots=_parse_spots(extra["spots"], err), reminders=_parse_reminders(extra["reminders"], err),
        build=_parse_build(extra["build"], err) if "build" in top_line else None,
    )
    if "build" in top_line and not (pb.build.plain or pb.build.openings):
        raise err("no build steps listed", top_line["build"])
    for v in pb.variants:
        if not variant_items(pb, v):
            raise item_err(f"variant {v.name!r} has no milestones (no shared item and none listing it)",
                           variant_line[v.name])
    return pb


def _split(text: str, lineno: int, err) -> tuple[str, str]:
    key, sep, value = text.partition(":")
    key = key.strip()
    if not sep or not key:
        raise err("expected 'key: value'", lineno)
    return key, _unquote(value.strip(), lambda m: err(m, lineno))


def _items(lines, keys, first: str, err) -> list[tuple[int, dict[str, str]]]:
    """Group `- key: value` items with their indented continuation lines."""
    out: list[tuple[int, dict[str, str]]] = []
    cur: dict[str, str] | None = None
    for lineno, _indent, text in lines:
        if text.startswith("- "):
            cur = {}
            out.append((lineno, cur))
            text = text[2:].strip()
        elif cur is None:
            raise err(f"expected '- {first}: ...'", lineno)
        key, value = _split(text, lineno, err)
        if key not in keys:
            raise err(f"unknown key {key!r} (allowed: {', '.join(sorted(keys))})", lineno)
        if key in cur:
            raise err(f"duplicate key {key!r}", lineno)
        cur[key] = value
    return out


def _parse_spots(lines, err) -> tuple[tuple[float, float], ...]:
    spots = []
    for lineno, raw in _items(lines, SPOT_KEYS, "x", err):
        coords = []
        for k in ("x", "z"):
            if k not in raw:
                raise err(f"spot is missing '{k}'", lineno)
            try:
                if "_" in raw[k]:
                    raise ValueError
                v = float(raw[k])
            except ValueError:
                raise err(f"{k} must be a finite, non-negative number, got {raw[k]!r}", lineno) from None
            if not math.isfinite(v) or v < 0:
                raise err(f"{k} must be a finite, non-negative number, got {raw[k]!r}", lineno)
            coords.append(v)
        spots.append((coords[0], coords[1]))
    return tuple(spots)


def _parse_reminders(lines, err) -> tuple[Reminder, ...]:
    out = []
    for lineno, raw in _items(lines, REMINDER_KEYS, "at", err):
        for k in ("at", "text"):
            if not raw.get(k):
                raise err(f"reminder needs a non-empty '{k}'", lineno)
        if not CLOCK_RE.fullmatch(raw["at"]):
            raise err(f"at must be m:ss (seconds 00 to 59), got {raw['at']!r}", lineno)
        if "faction" in raw and raw["faction"] not in FACTIONS:
            raise err(f"reminder faction must be one of {', '.join(FACTIONS)}, got {raw['faction']!r}", lineno)
        out.append(Reminder(at=raw["at"], text=raw["text"], faction=raw.get("faction")))
    return tuple(out)


def _parse_build(lines, err) -> Build:
    plain: dict[str, list[BuildStep]] = {}
    openings: dict[str, dict[str, list[BuildStep]]] = {}
    block_line: dict[tuple[str, ...], int] = {}
    stack: list[tuple[int, str]] = []          # (indent, key) of the open block keys
    cur: tuple[int, dict[str, str]] | None = None

    def finish() -> None:
        if cur is None:
            return
        lineno, raw = cur
        faction = stack[-1][1]
        for k in ("unit", "count", "by"):
            if not raw.get(k):
                raise err(f"build step needs a non-empty '{k}'", lineno)
        unit = raw["unit"]
        if not unit.startswith(faction) or unit == faction:
            raise err(f"unit {unit!r} must start with its faction key {faction!r}", lineno)
        if not re.fullmatch(r"[0-9]+", raw["count"]) or int(raw["count"]) < 1:
            raise err(f"count must be a positive integer, got {raw['count']!r}", lineno)
        if not CLOCK_RE.fullmatch(raw["by"]):
            raise err(f"by must be m:ss (seconds 00 to 59), got {raw['by']!r}", lineno)
        target = plain[faction] if len(stack) == 1 else openings[stack[0][1]][faction]
        target.append(BuildStep(unit=unit, count=int(raw["count"]), by=raw["by"]))

    for lineno, indent, text in lines:
        if text.startswith("- "):
            finish()
            if not stack or stack[-1][1] not in FACTIONS:
                raise err("a build step must sit under a faction key (arm, cor, leg)", lineno)
            cur = (lineno, {})
            text = text[2:].strip()
        else:
            key, value = _split(text, lineno, err)
            if not value:                       # a block key
                finish()
                cur = None
                while stack and stack[-1][0] >= indent:
                    stack.pop()
                if len(stack) == 0:
                    if key in OPENINGS:
                        if plain:
                            raise err("build mixes opening variants (veh, bots) with faction blocks", lineno)
                        if key in openings:
                            raise err(f"duplicate key {key!r}", lineno)
                        openings[key] = {}
                    elif key in FACTIONS:
                        if openings:
                            raise err("build mixes opening variants (veh, bots) with faction blocks", lineno)
                        if key in plain:
                            raise err(f"duplicate key {key!r}", lineno)
                        plain[key] = []
                    else:
                        raise err(f"unknown build key {key!r}: an opening key must be veh or bots, "
                                  f"a faction key arm, cor or leg", lineno)
                    block_line[(key,)] = lineno
                elif len(stack) == 1 and stack[0][1] in OPENINGS:
                    if key not in FACTIONS:
                        raise err(f"unknown key {key!r} under {stack[0][1]!r}: expected arm, cor or leg", lineno)
                    if key in openings[stack[0][1]]:
                        raise err(f"duplicate key {key!r}", lineno)
                    openings[stack[0][1]][key] = []
                    block_line[(stack[0][1], key)] = lineno
                else:
                    raise err(f"unexpected key {key!r}: a faction block holds '- unit:' steps only", lineno)
                stack.append((indent, key))
                continue
            if cur is None:
                raise err("expected '- unit: ...'", lineno)
        key, value = _split(text, lineno, err)
        if key not in STEP_KEYS:
            raise err(f"unknown key {key!r} (allowed: {', '.join(sorted(STEP_KEYS))})", lineno)
        if key in cur[1]:
            raise err(f"duplicate key {key!r}", lineno)
        cur[1][key] = value
    finish()
    for path, line in block_line.items():
        block = plain[path[0]] if plain else openings[path[0]]
        if len(path) == 2:
            block = block[path[1]]
        if not block:
            raise err(f"{'.'.join(path)}: no build steps listed", line)
    return Build(
        plain={k: tuple(v) for k, v in plain.items()},
        openings={o: {f: tuple(v) for f, v in d.items()} for o, d in openings.items()},
    )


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
    levers: tuple[Lever, ...] = ()   # the playbook's `levers`, for the constraint the match names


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
