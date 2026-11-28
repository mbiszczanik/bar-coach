import subprocess
import sys
import tomllib
from pathlib import Path

import barcoach

ROOT = Path(__file__).resolve().parent.parent


def test_version_matches_pyproject():
    data = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert barcoach.__version__ == data["project"]["version"]


def test_cli_version_flag():
    r = subprocess.run([sys.executable, "-m", "barcoach", "--version"],
                       capture_output=True, text=True, cwd=ROOT)
    assert r.returncode == 0
    assert r.stdout.strip() == f"barcoach {barcoach.__version__}"


def test_user_agent_carries_version():
    from barcoach.config import Config
    ua = Config(user_id=1, data_dir=Path("."), contact="discord: someone").user_agent
    assert ua == f"bar-coach/{barcoach.__version__} (discord: someone)"
