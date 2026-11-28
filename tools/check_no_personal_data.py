"""Scan for personal data before publishing: python tools/check_no_personal_data.py [--staged | --all | PATH...]"""
import argparse
import gzip
import io
import os
import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OPT_OUT = "CHECK_PRIVACY_NO_PATTERNS"
BAD_SUFFIXES = (".gz", ".db", ".db-wal", ".db-shm")
GZ_ALLOWED_PREFIXES = ("tests/fixtures/",)
PRIVATE_PATHS = {".personal-patterns", "state/player-model.md"}
PUBLIC_STATE = {"data/.gitkeep", "playbooks/.gitkeep", "state/player-model.example.md"}
MAX_PAYLOAD_BYTES = 16 * 1024 * 1024
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
WIN_PATH = re.compile(r"[A-Za-z]:[\\/](Users|repos)[\\/][^\\/\s\"']+")


POSIX_PATH = re.compile(r"/(?:home|Users)/[^/\s\"']+")


def load_patterns(path: Path) -> list[str]:
    out = []
    for line in path.read_text(encoding="utf-8-sig").splitlines():   # Windows editors may add a byte order mark
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def scan_text(text: str, patterns: list[str]) -> list[tuple[int, str]]:
    hits = []
    lows = [p.lower() for p in patterns]
    for n, line in enumerate(text.splitlines(), 1):
        for rx in (EMAIL, WIN_PATH, POSIX_PATH):
            hits += [(n, m.group(0)) for m in rx.finditer(line)]
        low = line.lower()
        hits += [(n, p) for p in lows if p in low]
    return hits


def check_file(name: str, data: bytes | None, patterns: list[str]) -> list[tuple[int, str]]:
    """name: repo-relative posix path. Line 0 marks a file-name hit."""
    if name in PRIVATE_PATHS or (name.startswith(("data/", "state/", "playbooks/", "build/")) and name not in PUBLIC_STATE):
        return [(0, "private local file")]
    hits = []
    if name.endswith(BAD_SUFFIXES) and not (name.endswith(".gz") and name.startswith(GZ_ALLOWED_PREFIXES)):
        hits.append((0, "forbidden file type"))
    if data is None:
        return hits
    if name.endswith(".gz"):
        try:
            with gzip.GzipFile(fileobj=io.BytesIO(data)) as stream:
                data = stream.read(MAX_PAYLOAD_BYTES + 1)
            if len(data) > MAX_PAYLOAD_BYTES:
                return hits + [(0, "compressed payload exceeds scan limit")]
        except (OSError, EOFError):
            return hits + [(0, "unreadable compressed payload")]
    if b"\0" in data:
        return hits + [(0, "unsupported binary content")]
    try:
        text = data.decode("utf-8")
    except UnicodeDecodeError:
        return hits + [(0, "invalid UTF-8 content")]
    return hits + scan_text(text, patterns)


def git_list(*args: str, root: Path = ROOT) -> list[str]:
    r = subprocess.run(["git", *args, "-z"], cwd=root, capture_output=True, check=True)
    return [x.decode("utf-8") for x in r.stdout.split(b"\0") if x]


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--staged", action="store_true")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--patterns", type=Path, default=ROOT / ".personal-patterns")
    ap.add_argument("--no-patterns", action="store_true", help=f"run without the private list (also {OPT_OUT}=1)")
    ap.add_argument("paths", nargs="*", type=Path)
    a = ap.parse_args(argv)
    if a.no_patterns or os.environ.get(OPT_OUT) == "1":
        patterns = []
        print("no private pattern list: coverage is limited to e-mail addresses and local paths")
    else:
        patterns = load_patterns(a.patterns) if a.patterns.is_file() else []
        if not patterns or any("\0" in p for p in patterns):   # NUL: a UTF-16 file, which would never match
            print(f"error: pattern list {a.patterns} is missing or holds no usable UTF-8 pattern; "
                  f"add one, or pass --no-patterns (or set {OPT_OUT}=1)", file=sys.stderr)
            return 2
    files: list[tuple[str, bytes]] = []
    if a.staged:
        for n in git_list("diff", "--cached", "--name-only", "--diff-filter=ACMRT"):
            r = subprocess.run(["git", "show", f":{n}"], cwd=ROOT, capture_output=True)
            if r.returncode == 0:
                files.append((n, r.stdout))
            else:
                print(f"error: cannot read staged content: {n}", file=sys.stderr)
                return 2
    elif a.all:
        for n in git_list("ls-files"):
            if (ROOT / n).is_file():
                files.append((n, (ROOT / n).read_bytes()))
            else:
                print(f"error: listed path is not a file: {n}", file=sys.stderr)
                return 2
    for p in a.paths:
        if not p.exists():
            print(f"error: {p} does not exist", file=sys.stderr)
            return 2
        rp = p.resolve()
        try:
            name = rp.relative_to(ROOT).as_posix()
        except ValueError:
            name = rp.as_posix()
        files.append((name, rp.read_bytes()))
    if not files and not a.paths and not (a.staged or a.all):
        ap.print_usage(sys.stderr)
        return 2
    total = 0
    for name, data in files:
        for line, text in check_file(name, data, patterns):
            print(f"{name}:{line}: {text}")
            total += 1
    print(f"{total} hit(s) in {len(files)} file(s), {len(patterns)} pattern(s) applied")
    return 1 if total else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, UnicodeError, subprocess.SubprocessError) as exc:
        print(f"error: scan could not complete ({type(exc).__name__})", file=sys.stderr)
        sys.exit(2)
