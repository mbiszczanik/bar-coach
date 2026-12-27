"""The docs and the code name the same subcommands, flags and metrics version."""

import argparse
import re
from pathlib import Path

from barcoach.cli import build_parser
from barcoach.compute import METRICS_VERSION

DOCS = Path(__file__).resolve().parent.parent / "docs"
FLAG = re.compile(r"(?<![\w-])--[a-z][a-z-]*")
EVERYWHERE = {"--help", "--root"}  # described once, in the intro of cli.md
OTHER_SECTIONS = {"Versioning and releases"}


def parser_flags() -> dict[str, set[str]]:
    sub = next(a for a in build_parser()._actions if isinstance(a, argparse._SubParsersAction))
    return {
        name: {o for a in p._actions for o in a.option_strings if o.startswith("--")} - EVERYWHERE
        for name, p in sub.choices.items()
    }


def mismatches(text: str) -> list[str]:
    """Every difference between cli.md and the parser, in both directions."""
    parts = re.split(r"^## (.+)$", text, flags=re.M)
    doc = {parts[i].strip(): set(FLAG.findall(parts[i + 1])) - EVERYWHERE
           for i in range(1, len(parts), 2) if parts[i].strip() not in OTHER_SECTIONS}
    code = parser_flags()
    out = [f"{name}: no section in cli.md" for name in code.keys() - doc.keys()]
    out += [f"{name}: section in cli.md, no such subcommand" for name in doc.keys() - code.keys()]
    for name in code.keys() & doc.keys():
        out += [f"{name} {flag}: not in cli.md" for flag in code[name] - doc[name]]
        out += [f"{name} {flag}: in cli.md, not in the parser" for flag in doc[name] - code[name]]
    return sorted(out)


def test_cli_doc_matches_parser():
    assert mismatches((DOCS / "cli.md").read_text(encoding="utf-8")) == []


def test_cli_doc_check_sees_a_missing_and_an_extra_flag():
    text = (DOCS / "cli.md").read_text(encoding="utf-8")
    assert "sync --budget: not in cli.md" in mismatches(text.replace("--budget", "budget"))
    extra = text.replace("## sync\n", "## sync\n\n`--turbo` goes faster.\n")
    assert "sync --turbo: in cli.md, not in the parser" in mismatches(extra)
    assert "sync: no section in cli.md" in mismatches(text.replace("## sync\n", "## synchronise\n"))


def test_data_model_states_the_current_metrics_version():
    text = (DOCS / "data-model.md").read_text(encoding="utf-8")
    assert f"The current value is {METRICS_VERSION}:" in text
    assert f"| {METRICS_VERSION} |" in text
