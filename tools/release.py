"""Release helper: suggest the next version, bump it, print a version's release notes.

    python tools/release.py suggest          # what is unreleased and which version it calls for
    python tools/release.py bump [X.Y.Z]     # write the version and date the Unreleased section
    python tools/release.py notes X.Y.Z      # the CHANGELOG section of X.Y.Z (release workflow)
"""

import argparse
import datetime
import re
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
UNRELEASED = "## [Unreleased]"
MAJOR_SECTIONS = {"Removed"}
MINOR_SECTIONS = {"Added", "Changed", "Deprecated"}
VERSION_RE = re.compile(r"(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)")


def as_tuple(version: str) -> tuple[int, ...]:
    return tuple(map(int, version.split(".")))


def current_version(root: Path) -> str:
    return tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]["version"]


def section(text: str, heading: str) -> str | None:
    """Body of the `## ` section that starts with heading, or None."""
    m = re.search(rf"^{re.escape(heading)}.*?$\n(.*?)(?=^## |\Z)", text, re.M | re.S)
    return m.group(1) if m else None


def unreleased_entries(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    kind = "Other"
    for line in (section(text, UNRELEASED) or "").splitlines():
        if line.startswith("### "):
            kind = line[4:].strip()
        elif line.startswith(("- ", "* ", "+ ")):
            counts[kind] = counts.get(kind, 0) + 1
    return counts


def is_breaking(text: str) -> bool:
    return "BREAKING" in (section(text, UNRELEASED) or "")


def next_version(version: str, counts: dict[str, int], breaking: bool) -> str | None:
    major, minor, patch = map(int, version.split("."))
    if not counts:
        return None
    # SemVer 0.x: a breaking change bumps the minor version, not the major one.
    if breaking or MAJOR_SECTIONS & counts.keys():
        return f"{major + 1}.0.0" if major else f"0.{minor + 1}.0"
    if MINOR_SECTIONS & counts.keys():
        return f"{major}.{minor + 1}.0"
    return f"{major}.{minor}.{patch + 1}"


def cmd_suggest(root: Path) -> int:
    text = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    version, counts = current_version(root), unreleased_entries(text)
    nxt = next_version(version, counts, is_breaking(text))
    if nxt is None:
        print(f"Version {version}: nothing under Unreleased, no release needed.")
        return 0
    listed = ", ".join(f"{n} {k}" for k, n in counts.items())
    print(f"Version {version}: {sum(counts.values())} unreleased entries ({listed}).")
    print(f"Suggested next version: {nxt}  (python tools/release.py bump {nxt})")
    return 0


def cmd_bump(root: Path, version: str | None, today: str) -> int:
    log = root / "CHANGELOG.md"
    text = log.read_text(encoding="utf-8")
    old = current_version(root)
    counts = unreleased_entries(text)
    new = version or next_version(old, counts, is_breaking(text))
    if not counts or new is None:
        print("Nothing under Unreleased: nothing to release.", file=sys.stderr)
        return 1
    if not VERSION_RE.fullmatch(new) or as_tuple(new) <= as_tuple(old):
        print(f"Not a X.Y.Z version above {old}: {new}", file=sys.stderr)
        return 2
    if f"## [{new}]" in text or text.count(UNRELEASED) != 1:
        print(f"CHANGELOG.md needs one {UNRELEASED} heading and no section for {new}.", file=sys.stderr)
        return 1
    # Prepare every edit first so a version line that does not match leaves all files untouched.
    edits = {log: text.replace(UNRELEASED, f"{UNRELEASED}\n\n## [{new}] - {today}", 1)}
    for path, key in ((root / "pyproject.toml", "version"), (root / "barcoach" / "__init__.py", "__version__")):
        src, n = re.subn(rf'^{key} = "{re.escape(old)}"', f'{key} = "{new}"', path.read_text(encoding="utf-8"),
                         count=1, flags=re.M)
        if n != 1:
            print(f'{path.name}: no line {key} = "{old}"; nothing written.', file=sys.stderr)
            return 1
        edits[path] = src
    for path, src in edits.items():
        path.write_text(src, encoding="utf-8")
    print(f"{old} -> {new}. Commit and merge through a pull request, then tag the commit that merged it:\n"
          f"  git fetch origin && git tag v{new} <merge commit of that PR> && git push origin v{new}")
    return 0


def cmd_notes(root: Path, version: str) -> int:
    version = version.removeprefix("v")
    if not VERSION_RE.fullmatch(version):
        print(f"Not a vX.Y.Z tag: v{version}", file=sys.stderr)
        return 2
    if version != (have := current_version(root)):
        print(f"Tag {version} does not match pyproject.toml version {have}.", file=sys.stderr)
        return 1
    body = section((root / "CHANGELOG.md").read_text(encoding="utf-8"), f"## [{version}]")
    if not body or not body.strip():
        print(f"CHANGELOG.md has no entries for {version}.", file=sys.stderr)
        return 1
    print(body.strip())
    return 0


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--root", type=Path, default=ROOT)
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("suggest")
    b = sub.add_parser("bump")
    b.add_argument("version", nargs="?")
    n = sub.add_parser("notes")
    n.add_argument("version")
    args = p.parse_args(argv)
    if args.cmd == "suggest":
        return cmd_suggest(args.root)
    if args.cmd == "bump":
        return cmd_bump(args.root, args.version, datetime.date.today().isoformat())
    return cmd_notes(args.root, args.version)


if __name__ == "__main__":
    sys.exit(main())
