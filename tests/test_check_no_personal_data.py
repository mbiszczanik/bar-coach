from pathlib import Path
import shutil, subprocess, sys
import pytest
from tools.check_no_personal_data import scan_text, load_patterns, check_file, git_list

TOOL = Path(__file__).resolve().parents[1] / "tools" / "check_no_personal_data.py"
VAR = "CHECK_PRIVACY_NO_PATTERNS"


@pytest.fixture(autouse=True)
def _no_inherited_opt_out(monkeypatch):
    monkeypatch.delenv(VAR, raising=False)   # CI sets it for the whole job


def _cli(*args):
    return subprocess.run([sys.executable, str(TOOL), *map(str, args)], capture_output=True, text=True)


def test_email_in_mailto_and_comment_is_found():
    hits = scan_text("x = 1  # ask " + "someone" + "@" + "example.org" + '\n<a href="mailto:' + "a.b@" + 'ex.pl">', [])
    assert [h[0] for h in hits] == [1, 2]


def test_windows_backslash_user_path_is_found():
    sep = chr(92)
    assert scan_text("see C:" + sep + "Users" + sep + "someone" + sep + "x", [])


def test_windows_forward_slash_user_path_is_found():
    assert scan_text("see E:/" + "repos/someone/y", [])


def test_literal_pattern_is_case_insensitive():
    assert scan_text("player NICKNAME here", ["nickname"])


def test_clean_text_has_no_hits():
    assert scan_text("def f():\n    return 1\n", ["nickname"]) == []


def test_load_patterns_skips_comments_and_blank(tmp_path):
    p = tmp_path / ".personal-patterns"; p.write_text("# c\n\nabc\n", encoding="utf-8")
    assert load_patterns(p) == ["abc"]


def test_cli_flags_gz_file_and_exits_1(tmp_path):
    (tmp_path / "m.json.gz").write_bytes(b"\x1f\x8b")
    r = subprocess.run([sys.executable, str(TOOL), "--no-patterns", str(tmp_path / "m.json.gz")], capture_output=True, text=True)
    assert r.returncode == 1 and "m.json.gz" in r.stdout


@pytest.mark.parametrize("content", [None, b"# only a comment\n\n", b"\xef\xbb\xbf"], ids=["missing", "empty", "only-mark"])
def test_cli_without_a_usable_pattern_list_exits_2_and_names_it(tmp_path, content):
    pats = tmp_path / "pats"
    if content is not None:
        pats.write_bytes(content)
    f = tmp_path / "ok.py"; f.write_text("x = 1\n")
    r = _cli("--patterns", pats, f)
    assert r.returncode == 2 and str(pats) in r.stderr


def test_cli_first_pattern_after_a_byte_order_mark_matches(tmp_path):
    pats = tmp_path / "pats"; pats.write_bytes(b"\xef\xbb\xbfsecretnick\n")
    f = tmp_path / "a.md"; f.write_text("hello secretnick\n")
    r = _cli("--patterns", pats, f)
    assert r.returncode == 1 and "secretnick" in r.stdout and "1 pattern(s) applied" in r.stdout


@pytest.mark.parametrize("how", ["flag", "variable"])
def test_cli_opt_out_says_coverage_is_limited_and_does_not_read_the_list(tmp_path, monkeypatch, how):
    pats = tmp_path / "pats"; pats.write_bytes(bytes([255]))   # reading it would fail the run
    f = tmp_path / "a.py"; f.write_text(EMAIL_TEXT)
    if how == "variable":
        monkeypatch.setenv(VAR, "1")
    r = _cli("--patterns", pats, *(["--no-patterns"] if how == "flag" else []), f)
    assert r.returncode == 1 and "a.py:1:" in r.stdout
    assert "limited to e-mail addresses and local paths" in r.stdout and "0 pattern(s) applied" in r.stdout


@pytest.mark.parametrize("value", ["0", "true", " 1", ""])
def test_cli_other_variable_values_still_require_the_list(tmp_path, monkeypatch, value):
    monkeypatch.setenv(VAR, value)
    f = tmp_path / "ok.py"; f.write_text("x = 1\n")
    assert _cli("--patterns", tmp_path / "none", f).returncode == 2


def test_gz_under_fixtures_prefix_is_not_flagged():
    assert check_file("tests/fixtures/a.json.gz", None, []) == []
    assert check_file("data/a.json.gz", None, [])


def test_nonexistent_path_exits_2(tmp_path):
    r = _cli("--no-patterns", tmp_path / "nope.py")
    assert r.returncode == 2 and "nope.py does not exist" in r.stderr


def test_unsupported_binary_file_is_rejected(tmp_path):
    f = tmp_path / "b.bin"; f.write_bytes(bytes([0]) + b"a" + b"@" + b"b.com")
    r = subprocess.run([sys.executable, str(TOOL), "--no-patterns", str(f)], capture_output=True, text=True)
    assert r.returncode == 1


def test_git_list_keeps_non_ascii_names(tmp_path):
    name = "za\u017c\u00f3\u0142\u0107.txt"
    (tmp_path / name).write_text("x\n", encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "add", "-A"], cwd=tmp_path, check=True)
    assert git_list("ls-files", root=tmp_path) == [name]
    assert git_list("diff", "--cached", "--name-only", "--diff-filter=ACMR", root=tmp_path) == [name]


EMAIL_TEXT = "x = '" + "someone" + "@" + "example.org" + "'\n"


def _repo(tmp_path):
    (tmp_path / "tools").mkdir()
    shutil.copy(TOOL, tmp_path / "tools" / TOOL.name)
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    return tmp_path


def _run(repo, *args):
    return subprocess.run([sys.executable, str(repo / "tools" / TOOL.name), "--no-patterns", *args],
                          cwd=repo, capture_output=True, text=True)


def test_cli_staged_scans_index_not_working_copy(tmp_path):
    repo = _repo(tmp_path)
    f = repo / "a.py"; f.write_text("x = 1\n")
    subprocess.run(["git", "add", "a.py"], cwd=repo, check=True)
    f.write_text(EMAIL_TEXT)
    assert _run(repo, "--staged").returncode == 0


def test_cli_staged_flags_staged_hit_after_working_copy_cleaned(tmp_path):
    repo = _repo(tmp_path)
    f = repo / "a.py"; f.write_text(EMAIL_TEXT)
    subprocess.run(["git", "add", "a.py"], cwd=repo, check=True)
    f.write_text("x = 1\n")
    r = _run(repo, "--staged")
    assert r.returncode == 1 and "a.py:1:" in r.stdout


def test_cli_all_scans_tracked_files(tmp_path):
    repo = _repo(tmp_path)
    (repo / "a.py").write_text(EMAIL_TEXT)
    subprocess.run(["git", "add", "a.py"], cwd=repo, check=True)
    r = _run(repo, "--all")
    assert r.returncode == 1 and "a.py:1:" in r.stdout


def test_cli_literal_pattern_from_patterns_file(tmp_path):
    pats = tmp_path / "pats"; pats.write_text("# c\nsecretnick\n", encoding="utf-8")
    f = tmp_path / "a.md"; f.write_text("hello SecretNick\n")
    r = subprocess.run([sys.executable, str(TOOL), "--patterns", str(pats), str(f)], capture_output=True, text=True)
    assert r.returncode == 1 and "secretnick" in r.stdout


def test_gzip_payload_is_scanned():
    import gzip
    assert check_file("tests/fixtures/a.json.gz", gzip.compress(EMAIL_TEXT.encode()), [])


def test_corrupt_gzip_is_rejected():
    assert check_file("tests/fixtures/a.json.gz", b"broken", [])


def test_nested_license_and_plan_are_scanned():
    for name in ("docs/LICENSE", "docs/PLAN.md", "PLAN.md", "LICENSE"):
        assert check_file(name, EMAIL_TEXT.encode(), [])


def test_posix_user_paths_are_found():
    for prefix in ("/home/", "/Users/"):
        assert scan_text(prefix + "example-user/project", [])


def test_private_player_model_is_rejected_without_known_identity():
    assert check_file("state/player-model.md", b"## Notes", [])


def test_missing_tracked_file_fails(tmp_path):
    repo = _repo(tmp_path)
    f = repo / "a.py"
    f.write_text("x = 1")
    subprocess.run(["git", "add", "a.py"], cwd=repo, check=True)
    f.unlink()
    assert _run(repo, "--all").returncode != 0


def test_unreadable_staged_object_fails(tmp_path):
    repo = _repo(tmp_path)
    subprocess.run(["git", "update-index", "--add", "--cacheinfo", "100644," + "f" * 40 + ",broken.txt"], cwd=repo, check=True)
    assert _run(repo, "--staged").returncode != 0


def test_oversized_compressed_payload_is_rejected():
    import gzip
    from tools.check_no_personal_data import MAX_PAYLOAD_BYTES
    data = gzip.compress(b"a" * (MAX_PAYLOAD_BYTES + 1))
    assert check_file("tests/fixtures/large.json.gz", data, [])


def test_invalid_utf8_is_rejected():
    assert check_file("notes.md", bytes([255]), [])


def test_private_directories_are_rejected_without_identity_patterns():
    for name in ("data/raw/example.json", "state/notes.md", "build/report.html", "playbooks/map/geo.md"):
        assert check_file(name, b"private data", [])
    assert check_file("data/.gitkeep", b"", []) == []
    assert check_file("playbooks/.gitkeep", b"", []) == []
    assert check_file("tests/fixtures/playbooks/example-map/geo.md", b"# Geo", []) == []
    assert check_file("state/player-model.example.md", b"# Player model", []) == []


def test_binary_content_after_text_prefix_is_rejected():
    import gzip
    data = b"a" * 8192 + bytes([0])
    assert check_file("payload.bin", data, [])
    assert check_file("tests/fixtures/payload.json.gz", gzip.compress(data), [])


def test_cli_pattern_list_with_nul_characters_exits_2(tmp_path):
    pats = tmp_path / "pats"; pats.write_bytes("secretnick".encode("utf-16-le"))   # would never match anything
    f = tmp_path / "a.md"; f.write_text("hello secretnick")
    r = _cli("--patterns", pats, f)
    assert r.returncode == 2 and str(pats) in r.stderr


def test_cli_staged_scans_a_type_change(tmp_path):
    repo = _repo(tmp_path)
    blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=repo, input="target", capture_output=True,
                          text=True, check=True).stdout.strip()
    subprocess.run(["git", "update-index", "--add", "--cacheinfo", f"120000,{blob},a.py"], cwd=repo, check=True)
    tree = subprocess.run(["git", "write-tree"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
    commit = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t", "commit-tree", tree, "-m", "link"],
                            cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
    subprocess.run(["git", "update-ref", "HEAD", commit], cwd=repo, check=True)
    (repo / "a.py").write_text(EMAIL_TEXT)
    subprocess.run(["git", "-c", "core.symlinks=true", "add", "a.py"], cwd=repo, check=True)
    status = subprocess.run(["git", "diff", "--cached", "--name-status"], cwd=repo, capture_output=True, text=True).stdout
    if not status.startswith("T"):   # force a regular-file entry where git kept the link mode
        new = subprocess.run(["git", "hash-object", "-w", "a.py"], cwd=repo, capture_output=True, text=True, check=True).stdout.strip()
        subprocess.run(["git", "update-index", "--cacheinfo", f"100644,{new},a.py"], cwd=repo, check=True)
    r = _run(repo, "--staged")
    assert r.returncode == 1 and "a.py:1:" in r.stdout
