from pathlib import Path

import pytest

from tools.release import main, next_version, unreleased_entries

CHANGELOG = """# Changelog

## [Unreleased]

### Added

- New thing.

### Fixed

- A bug.
- Another bug.

## [0.1.0] - 2026-01-01

### Added

- First release.
"""


def make_repo(tmp_path: Path, changelog: str = CHANGELOG, version: str = "0.1.0") -> Path:
    (tmp_path / "barcoach").mkdir()
    (tmp_path / "pyproject.toml").write_text(f'[project]\nname = "x"\nversion = "{version}"\n', encoding="utf-8")
    (tmp_path / "barcoach" / "__init__.py").write_text(f'"""Doc."""\n\n__version__ = "{version}"\n', encoding="utf-8")
    (tmp_path / "CHANGELOG.md").write_text(changelog, encoding="utf-8")
    return tmp_path


def test_unreleased_entries_counts_per_section():
    assert unreleased_entries(CHANGELOG) == {"Added": 1, "Fixed": 2}


@pytest.mark.parametrize("version,counts,breaking,expected", [
    ("0.1.0", {}, False, None),
    ("0.1.3", {"Fixed": 1}, False, "0.1.4"),
    ("0.1.3", {"Added": 1, "Fixed": 1}, False, "0.2.0"),
    ("0.1.3", {"Removed": 1}, False, "0.2.0"),
    ("1.4.2", {"Removed": 1}, False, "2.0.0"),
    ("1.4.2", {"Fixed": 1}, True, "2.0.0"),
    ("1.4.2", {"Changed": 1}, False, "1.5.0"),
])
def test_next_version(version, counts, breaking, expected):
    assert next_version(version, counts, breaking) == expected


def test_suggest_prints_next_version(tmp_path, capsys):
    assert main(["--root", str(make_repo(tmp_path)), "suggest"]) == 0
    assert "Suggested next version: 0.2.0" in capsys.readouterr().out


def test_suggest_with_empty_unreleased(tmp_path, capsys):
    root = make_repo(tmp_path, CHANGELOG.split("### Added", 1)[0] + "## [0.1.0] - 2026-01-01\n")
    assert main(["--root", str(root), "suggest"]) == 0
    assert "no release needed" in capsys.readouterr().out


def test_bump_writes_version_and_dates_section(tmp_path):
    root = make_repo(tmp_path)
    assert main(["--root", str(root), "bump"]) == 0
    assert 'version = "0.2.0"' in (root / "pyproject.toml").read_text(encoding="utf-8")
    assert '__version__ = "0.2.0"' in (root / "barcoach" / "__init__.py").read_text(encoding="utf-8")
    log = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert log.index("## [Unreleased]") < log.index("## [0.2.0] - ") < log.index("- New thing.")
    assert unreleased_entries(log) == {}
    assert main(["--root", str(root), "notes", "v0.2.0"]) == 0


def test_unreleased_entries_accepts_other_bullet_markers():
    assert unreleased_entries("## [Unreleased]\n\n### Fixed\n\n* One.\n+ Two.\n") == {"Fixed": 2}


@pytest.mark.parametrize("version", ["0.1.0", "0.0.9", "0.02.0", "1.0"])
def test_bump_refuses_bad_or_lower_version(tmp_path, version):
    root = make_repo(tmp_path)
    before = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert main(["--root", str(root), "bump", version]) == 2
    assert (root / "CHANGELOG.md").read_text(encoding="utf-8") == before


def test_bump_refuses_empty_unreleased_even_with_explicit_version(tmp_path):
    root = make_repo(tmp_path, CHANGELOG.split("### Added", 1)[0] + "## [0.1.0] - 2026-01-01\n")
    before = (root / "pyproject.toml").read_text(encoding="utf-8")
    assert main(["--root", str(root), "bump", "0.2.0"]) == 1
    assert (root / "pyproject.toml").read_text(encoding="utf-8") == before


def test_bump_writes_nothing_when_a_version_line_does_not_match(tmp_path):
    root = make_repo(tmp_path)
    (root / "pyproject.toml").write_text("[project]\nname = 'x'\nversion = '0.1.0'\n", encoding="utf-8")
    before = (root / "CHANGELOG.md").read_text(encoding="utf-8")
    assert main(["--root", str(root), "bump"]) == 1
    assert (root / "CHANGELOG.md").read_text(encoding="utf-8") == before
    assert '"0.1.0"' in (root / "barcoach" / "__init__.py").read_text(encoding="utf-8")


def test_notes_rejects_tag_that_does_not_match(tmp_path, capsys):
    assert main(["--root", str(make_repo(tmp_path)), "notes", "v9.9.9"]) == 1
    assert "does not match" in capsys.readouterr().err


def test_notes_prints_section(tmp_path, capsys):
    assert main(["--root", str(make_repo(tmp_path)), "notes", "v0.1.0"]) == 0
    assert capsys.readouterr().out.strip() == "### Added\n\n- First release."
