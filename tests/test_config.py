from pathlib import Path

import pytest

from barcoach.config import Config


def test_paths_derive_from_data_dir(tmp_path):
    cfg = Config(user_id=1, data_dir=tmp_path)
    assert cfg.raw_dir == tmp_path / "raw"
    assert cfg.db_path == tmp_path / "barcoach.db"


def test_defaults_are_polite():
    cfg = Config(user_id=1, data_dir=Path("x"))
    assert cfg.min_interval_s >= 1.0
    assert cfg.request_budget <= 100
    assert "bar-coach" in cfg.user_agent
    assert cfg.gamemodes == frozenset({3})


def test_user_agent_carries_the_contact():
    cfg = Config(user_id=1, data_dir=Path("x"), contact="discord: someone")
    assert cfg.user_agent.startswith("bar-coach/") and cfg.user_agent.endswith("(discord: someone)")


def test_require_contact_rejects_missing_and_unusable_values():
    for bad in ("", "ab", "x" * 101, "caf\u00e9 name", "line\nbreak"):
        with pytest.raises(RuntimeError, match="BARCOACH_CONTACT"):
            Config(user_id=1, data_dir=Path("x"), contact=bad).require_contact()
    Config(user_id=1, data_dir=Path("x"), contact="discord: someone").require_contact()


def test_from_env_reads_contact(monkeypatch, tmp_path):
    monkeypatch.setenv("BARCOACH_USER_ID", "1")
    monkeypatch.setenv("BARCOACH_CONTACT", "  discord: someone  ")
    assert Config.from_env(root=tmp_path).contact == "discord: someone"


def test_from_env_requires_user_id(monkeypatch, tmp_path):
    monkeypatch.delenv("BARCOACH_USER_ID", raising=False)
    with pytest.raises(RuntimeError, match="BARCOACH_USER_ID"):
        Config.from_env(root=tmp_path)


def test_from_env_reads_user_id(monkeypatch, tmp_path):
    monkeypatch.setenv("BARCOACH_USER_ID", "9001")
    cfg = Config.from_env(root=tmp_path)
    assert cfg.user_id == 9001
    assert cfg.data_dir == tmp_path / "data"


def test_from_env_rejects_non_integer_user_id(monkeypatch, tmp_path):
    monkeypatch.setenv("BARCOACH_USER_ID", "rexz")
    with pytest.raises(RuntimeError, match="must be an integer"):
        Config.from_env(root=tmp_path)


def test_playbooks_dir_is_next_to_data(tmp_path, monkeypatch):
    from barcoach.config import Config

    monkeypatch.setenv("BARCOACH_USER_ID", "1")
    assert Config.from_env(root=tmp_path).playbooks_dir == tmp_path / "playbooks"


def test_player_model_path_is_under_state(tmp_path, monkeypatch):
    monkeypatch.setenv("BARCOACH_USER_ID", "1")
    assert Config.from_env(root=tmp_path).player_model_path == tmp_path / "state" / "player-model.md"


def test_generated_player_model_is_ignored(tmp_path):
    import subprocess
    from barcoach.trends import update_player_model
    repo = Path(__file__).resolve().parents[1]
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    (tmp_path / ".gitignore").write_text((repo / ".gitignore").read_text())
    cfg = Config(user_id=1, data_dir=tmp_path / "data")
    update_player_model(cfg.player_model_path, "Private coaching notes")
    result = subprocess.run(["git", "status", "--porcelain", "--untracked-files=all"], cwd=tmp_path, capture_output=True, text=True, check=True)
    assert "player-model.md" not in result.stdout
    assert cfg.player_model_path.read_text().count("Private coaching notes") == 1
