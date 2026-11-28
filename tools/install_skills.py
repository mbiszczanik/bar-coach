"""Link skills/ into each agent harness's skill folder: python tools/install_skills.py [--harness NAME|all]"""
import argparse
import os
import stat
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
HARNESSES = {"claude": ".claude/skills", "copilot": ".github/skills", "codex": ".agents/skills"}
CMD_UNSAFE = '&|^<>"%'


def cmd_unsafe(*paths: Path) -> str | None:
    """First character in any path that cmd /c would interpret, else None."""
    for p in paths:
        for ch in str(p):
            if ch in CMD_UNSAFE:
                return ch
    return None


def _is_link(p: Path) -> bool:
    if os.path.islink(p):
        return True
    try:
        attrs = getattr(os.lstat(p), "st_file_attributes", 0)
    except OSError:
        return False
    return bool(attrs & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0))


def link_dir(target: Path, link: Path) -> str:
    """Point `link` at `target`: "created", "exists" (already links there) or "refused" (anything else in the way)."""
    target, link = Path(os.path.abspath(target)), Path(os.path.abspath(link))
    if _is_link(link):
        return "exists" if link.resolve() == target.resolve() else "refused"
    if os.path.lexists(link):
        return "refused"
    link.parent.mkdir(parents=True, exist_ok=True)
    if os.name == "nt":
        bad = cmd_unsafe(link, target)
        if bad:
            raise OSError(f"path contains {bad!r}, which cmd would interpret; link it by hand")
        # Junctions need no admin rights or developer mode, unlike symlinks.
        r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, text=True)
        if r.returncode != 0:
            raise OSError(f"mklink /J failed for {link}: {r.stdout}{r.stderr}".strip())
    else:
        os.symlink(target, link, target_is_directory=True)
    return "created"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Link skills/ into agent harness folders.")
    ap.add_argument("--harness", choices=[*HARNESSES, "all"], default="all")
    ap.add_argument("--root", type=Path, default=ROOT, help="repository root (default: this checkout)")
    args = ap.parse_args(argv)
    if not (args.root / "skills").is_dir():
        print(f"error: {args.root / 'skills'} not found; pass --root of a bar-coach checkout", file=sys.stderr)
        return 2
    names = list(HARNESSES) if args.harness == "all" else [args.harness]
    failures = 0
    for name in names:
        link = args.root / HARNESSES[name]
        try:
            result = link_dir(args.root / "skills", link)
        except OSError as e:
            failures += 1
            print(f"{name}: {HARNESSES[name]} failed: {e}", file=sys.stderr)
            continue
        print(f"{name}: {HARNESSES[name]} {result}")
        if result == "refused":
            failures += 1
            print(f"  {link} exists and is not a link to skills/; move it away and re-run", file=sys.stderr)
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
