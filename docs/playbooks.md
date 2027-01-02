# Playbooks

A playbook describes the build line a map position is expected to play. `analyze`
grades your milestones against it and `render` turns every playbook into one HTML page.
The markdown files are the source; the page is only a view.

The repository ships no playbooks. Each player writes their own for the maps and
positions they play, and `playbooks/` is ignored by git (only `playbooks/.gitkeep` is
tracked). `tests/fixtures/playbooks/example-map/geo.md` is an invented, complete
example with two lines; copy its structure, not its content.

## File layout

`playbooks/<map-slug>/<spot-slug>.md`, for example
`playbooks/supreme-isthmus-v2-1/second-front.md`. A slug is the map name or the Gex
start-spot label lower-cased, with every run of other characters replaced by `-`. A
position without a file simply gets no playbook section.

A file holds prose for humans and exactly one fenced `yaml` block. The block is read by
a small standard-library parser for this one shape, not by a YAML library.

## The yaml block

```yaml
milestones:
  - id: t1_geo              # required, a known milestone id
    stage: opening          # optional; items of one stage may come in any order
    target_s: 240           # optional fixed target in seconds
    note: free text         # optional
    optional: true          # optional; not reaching it is "skipped", not "missed"
    variant: eco            # optional comma list of variant names; default: every variant
variants:                   # optional
  - name: self-tech         # required, unique, no comma
    when: t2_lab            # optional comma list: all must be reached
    unless: t2_con_received # optional comma list: all must be absent
    note: free text         # optional
  - name: eco               # the default: no when/unless, listed last
levers:                     # optional, after variants
  - constraint: build_power # required: build_power, metal_income, energy_waste or idle_army
    do: Construction Turret 7 by 7:15, all on assist of the T2 plant   # required
```

Five more top-level keys feed the in-game checklist widget (`python -m barcoach widget`,
`docs/widget.md`). All are optional; `milestones` stays required, and `analyze` and
`render` ignore them:

```yaml
map: Supreme Isthmus v2.1   # exact in-game map name; required when spots is present
alternative_to: tech        # optional: this is another build order for tech.md of the same map
spots:                      # start positions of this spot, from "/luaui barcoach where"
  - x: 1000
    z: 2000
reminders:
  - at: "6:30"              # m:ss
    text: 4 T2 extractors, then the advanced geothermal
    faction: arm            # optional: arm, cor or leg; default: every faction
build:                      # faction blocks (arm, cor, leg) ...
  arm:
    - unit: armnanotc       # must start with its faction key
      count: 5              # positive integer
      by: "4:50"            # m:ss, seconds 00 to 59
```

- `map` is the in-game map name, version included. The folder must be its slug
  (`Supreme Isthmus v2.1` is `supreme-isthmus-v2-1`); `widget` refuses a playbook with
  `spots` whose `map` is missing or does not match.
- `alternative_to` is the file name, without `.md`, of the position's main playbook on the
  same map. Both need a `build`, and the main one must not be an alternative itself. The
  widget then switches between them with a click. An alternative needs no `spots`: the main
  playbook's start positions select the main one.
- `spots` takes finite, non-negative `x` and `z`; record both sides of a mirrored map.
- `reminders` take a non-empty `text` and an `at` as `m:ss`. With the optional `faction`
  (`arm`, `cor` or `leg`) the widget shows the reminder only to a player of that faction.
- `build` holds either faction blocks directly, or opening variants chosen by your
  first factory, `build.veh.<faction>` and `build.bots.<faction>`; mixing the two is an
  error. A unit name that is valid but unknown to the game is reported by the widget in
  the game, not by the parser.
- Any other key inside `spots`, `reminders` or `build` is an error naming file and line.

Milestone keys: `id`, `stage`, `target_s`, `note`, `optional`, `variant`. Variant keys:
`name`, `when`, `unless`, `note`. Lever keys: `constraint`, `do`. Any other key is an error.

Rules the parser enforces, each failure naming the file and, where possible, the line:

- `stage` defaults to the id. Items of one stage must be listed together; a stage
  reused after another one is an error.
- `target_s` is a finite, non-negative number; `optional` is `true` or `false`.
- A comment starts at ` #` (space, hash), even inside quotes, so a note cannot
  contain one. One matching pair of quotes around a value is stripped.
- `levers` is optional and comes after `variants`. Each entry needs a `constraint` and a
  `do` text; a `constraint` that is not one of the four candidates of `docs/metrics.md`
  ("Constraints") is an error naming the file and line. A lever is what to change when
  that limit binds; `analyze` quotes the one matching the match's binding constraint.
- Exactly one variant has neither `when` nor `unless`, and it is listed last.
- Files are UTF-8; a leading BOM is tolerated.

Milestone ids: `t1_geo`, `metal_donated`, `t2_con_received`, `t2_mex`, `adv_geo`,
`fusion`, `t2_lab`, `commander_selfd`, and the choices and plays `vent_advanced`,
`vent_safe`, `air_plant`, `bomber_pack`, `stealth_raid`, `t2_artillery`,
`static_defense`. Each is the in-game time a team first started the step; for
example `t2_con_received` is the first T2 structure built before the team owned a T2
builder of its own, and `bomber_pack` the sixth bomber. Detectors live in
`barcoach/milestones.py`.

## Writing your own

1. Run `python -m barcoach analyze latest`: its header shows the map name and your
   position label for that match.
2. Create `playbooks/<map-slug>/<spot-slug>.md` from those two names (slug rule
   above).
3. Write the prose for humans and one `yaml` block with the milestones you want
   graded. Start small: a few required milestones and a target only where you have a
   rule of your own; the rest comes from the top quartile's data.
4. Check it: `python -m barcoach render` names the file and line of any mistake, and
   `analyze` then grades matches on that position against it.

An agent can draft a file from the output of `analyze`, `explore` and `buildorder`;
you decide what goes in.

## How analyze grades a playbook

1. Variant selection: the first variant whose `when` milestones were all reached and
   whose `unless` milestones were all absent; the default always matches.
2. The line is every item without `variant` plus the items naming the chosen variant.
3. Target: `target_s` when given; otherwise the median time of the top skill quartile
   on that position and line, when at least 5 of those teams reached it.
4. Status: `on time` or `late` against the target, `hit` when there is no target,
   `missed` when a required step was not reached, `skipped` for an optional one.
5. A required step reached before a step of an earlier stage is flagged out of order.
   Optional steps are graded by tempo only and never out of order.

The tests parse the invented playbooks in `tests/fixtures/playbooks/`; your own
playbooks are never read by the test suite.

## Prose sections

The prose is split by `##` headings:

- `## General`: general advice. It and every other `##` section that is not a
  variant section go to the position's General tab, together with the players to
  watch.
- `## Variant: <name>`: the prose for one line, shown in that variant's tab next to
  its tempo chart and numbers. `<name>` must match a `variants[].name` in the block
  (case-insensitive); a section whose name matches no variant still gets a tab, but
  without numbers. The Polish heading `## Wariant: <name>` is still accepted.
- `## Editing the block`: notes for whoever edits the yaml. Hidden from the page.

A personal `## Practice build order` (a timeline, counts by minute and where you
deviate) does not belong in a playbook: the `buildorder` skill writes it only when you
ask, under its own heading in your local, ignored
`state/player-model.md`, outside the trends markers. It may be in your own language and
is never committed.

The H1 title and the yaml block never appear on the page. Supported markdown: `##` to
`####` headings, paragraphs, `-` lists with one nested level, pipe tables, fenced code,
`code` and **bold**.
