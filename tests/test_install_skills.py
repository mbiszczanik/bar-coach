import subprocess
import sys
from pathlib import Path

from tools.install_skills import link_dir

TOOL = Path(__file__).resolve().parents[1] / "tools" / "install_skills.py"


def _skills(root):
    target = root / "skills"
    (target / "sync").mkdir(parents=True)
    (target / "sync" / "SKILL.md").write_text("x", encoding="utf-8")
    return target


def test_link_dir_creates_and_is_idempotent(tmp_path):
    target = _skills(tmp_path)
    link = tmp_path / ".github" / "skills"
    assert link_dir(target, link) == "created"
    assert (link / "sync" / "SKILL.md").read_text(encoding="utf-8") == "x"
    assert link.resolve() == target.resolve()
    assert link_dir(target, link) == "exists"


def test_link_dir_refuses_real_directory(tmp_path):
    target = _skills(tmp_path)
    link = tmp_path / ".claude" / "skills"
    link.mkdir(parents=True)
    (link / "mine.md").write_text("keep", encoding="utf-8")
    assert link_dir(target, link) == "refused"
    assert [p.name for p in link.iterdir()] == ["mine.md"]
    assert (link / "mine.md").read_text(encoding="utf-8") == "keep"


def test_cli_all_exits_1_when_refused(tmp_path):
    _skills(tmp_path)
    (tmp_path / ".agents" / "skills").mkdir(parents=True)
    r = subprocess.run([sys.executable, str(TOOL), "--harness", "all", "--root", str(tmp_path)],
                       capture_output=True, text=True)
    assert r.returncode == 1, r.stdout + r.stderr
    assert (tmp_path / ".claude" / "skills" / "sync" / "SKILL.md").exists()
    assert (tmp_path / ".github" / "skills" / "sync" / "SKILL.md").exists()
    assert "refused" in r.stdout


def test_cli_one_harness_exits_0(tmp_path):
    _skills(tmp_path)
    r = subprocess.run([sys.executable, str(TOOL), "--harness", "claude", "--root", str(tmp_path)],
                       capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    assert (tmp_path / ".claude" / "skills" / "sync").exists()
    assert not (tmp_path / ".github").exists()


def test_cli_link_failure_is_reported_and_others_still_run(tmp_path, monkeypatch, capsys):
    import tools.install_skills as inst

    _skills(tmp_path)
    real, tried = inst.link_dir, []

    def flaky(target, link):
        tried.append(Path(link).relative_to(tmp_path).as_posix())
        if tried[-1] == ".claude/skills":
            raise OSError("mklink /J failed")
        return real(target, link)

    monkeypatch.setattr(inst, "link_dir", flaky)
    assert inst.main(["--harness", "all", "--root", str(tmp_path)]) == 1
    assert tried == [".claude/skills", ".github/skills", ".agents/skills"]
    assert (tmp_path / ".agents" / "skills" / "sync").exists()
    assert "failed" in capsys.readouterr().err


def test_cli_missing_skills_dir_exits_2(tmp_path):
    r = subprocess.run([sys.executable, str(TOOL), "--harness", "all", "--root", str(tmp_path)],
                       capture_output=True, text=True)
    assert r.returncode == 2, r.stdout + r.stderr
    assert "skills" in r.stderr and not (tmp_path / ".claude").exists()


def test_cmd_unsafe_paths_are_detected():
    from tools.install_skills import cmd_unsafe

    assert cmd_unsafe(Path("C:/a/b"), Path("C:/a/c")) is None
    for ch in '&|^<>"%':
        assert cmd_unsafe(Path("C:/a/b"), Path(f"C:/x{ch}y")) == ch
