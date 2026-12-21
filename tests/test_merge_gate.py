"""tools/merge_gate.py: each blocking input has a case that must fail, so a gate that always passes is caught."""

import contextlib
import importlib.util
import io
import sys
import unittest
from pathlib import Path
from unittest import mock

spec = importlib.util.spec_from_file_location("merge_gate_under_test", Path(__file__).resolve().parent.parent / "tools" / "merge_gate.py")
merge_gate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(merge_gate)
evaluate = merge_gate.evaluate

HEAD = "1a2b3c4d5e" * 4
HIGH = f"An independent review was run (2 rounds, high risk); accepted findings applied: 3; reviewed at {HEAD}."
LOW = f"A low-risk review was run (1 round); accepted findings applied: 0; reviewed at {HEAD}."
GREEN = [{"name": "test", "state": "SUCCESS"}]


def run(body=HIGH, files=("src/a.py",), checks=GREEN, head=HEAD):
    return evaluate("text\n" + body + "\n", head, list(files), list(checks))


class MergeGateTests(unittest.TestCase):
    def test_clean_pull_request_passes(self):
        self.assertEqual(run(), [])
        self.assertEqual(run(LOW), [])
        self.assertEqual(run(f"A medium-risk review was run (1 round); accepted findings applied: 2; reviewed at {HEAD}."), [])

    def test_reason_for_a_third_round_may_hold_parentheses(self):
        for reason in ("check (twice)", "check (twice) again"):
            self.assertEqual(run(f"An independent review was run (3 rounds, the third asked by the maintainer: {reason}); "
                                 f"accepted findings applied: 4; reviewed at {HEAD}."), [], reason)

    def test_exactly_one_review_line_that_parses(self):
        two = ["more than one review line"]
        for bad in (HIGH[:-1], HIGH.replace(HEAD, "f" * 40)[:-1], "- " + HIGH, "1. " + HIGH, HIGH.replace("An ", "An\u00a0"), "> " + HIGH.upper(), "**An independent review** ran.",
                    "A high-risk review was run.", LOW.replace("(1 round)", "(2 rounds)")):
            self.assertEqual(run(HIGH + "\n" + bad), two, bad)
            self.assertEqual(run(bad + "\r\n\r\n" + HIGH), two, bad)
            self.assertEqual(run(bad), ["review line does not parse"], bad)
        self.assertEqual(run(HIGH + "\n" + HIGH), two)
        self.assertEqual(run(HIGH + "\n" + LOW), two)
        self.assertEqual(run("The text says that an independent review was planned.\n" + HIGH), [], "a mention inside a sentence")

    def test_missing_or_failed_review_blocks(self):
        for body in ("", "An independent review was not run: round 1 of 2 failed.",
                     "A low-risk review was not run: no time.", HIGH.replace("2 rounds", "0 rounds"), HIGH + " Round 2 of 2 failed.",
                     "An independent review was run (2 rounds, high risk)."):
            self.assertTrue(run(body), body)

    def test_review_line_must_name_the_head_commit(self):
        line = "An independent review was run (2 rounds, high risk); accepted findings applied: 3{}."
        self.assertEqual(run(line.format("; reviewed at " + HEAD)), [])
        self.assertEqual(run(head="f" * 40), [f"review line is stale: reviewed at {HEAD}, the head is {'f' * 40}"])
        self.assertTrue(run(head=HEAD[:7] + "f" * 33), "a later commit that shares the short hash")
        self.assertTrue(run(line.format("; reviewed at " + HEAD[:7])), "a short hash of the head")
        self.assertEqual(run(line.format("")), ["review line names no reviewed commit"])
        for bad in ("", "HEAD", HEAD + "1", HEAD.upper()):
            self.assertTrue(run(line.format("; reviewed at " + bad)), bad)
        self.assertTrue(run(HIGH + "\n" + line.format("; reviewed at " + "9" * 40)), "a stale line beside a current one")
        self.assertTrue(run(head=""))

    def test_protected_path_blocks(self):
        for path in (".github/workflows/ci.yml", "CODEOWNERS", "AGENTS.md", "docs/adr/0001.md", "tools/merge_gate.py"):
            self.assertIn("protected", " ".join(run(files=("src/a.py", path))), path)

    def test_checks_must_run_and_be_green(self):
        self.assertTrue(run(checks=[]))
        self.assertTrue(run(checks=[{"name": "merge-gate", "state": "PENDING"}]), "the gate itself is not evidence")
        self.assertTrue(run(checks=GREEN + [{"name": "lint", "state": "FAILURE"}]))
        self.assertTrue(run(checks=GREEN + [{"name": "lint", "state": "PENDING"}]))

    def test_unreadable_diff_blocks(self):
        self.assertTrue(run(files=()))
        self.assertTrue(run(files=[f"src/{i}.py" for i in range(3000)]))
        with self.assertRaises(ValueError):
            merge_gate.changed_paths("src/a.py\n")

    def test_nested_and_differently_cased_protected_names_block(self):
        for path in ("docs/CODEOWNERS", "pkg/AGENTS.md", "agents.MD", "keys/server.PEM", "Docs/ADR/0002.md", ".GitHub/workflows/x.yml"):
            self.assertTrue(run(files=("src/a.py", path)), path)
        self.assertEqual(run(files=("src/agents_notes.py",)), [])

    def test_rename_out_of_a_protected_path_blocks(self):
        paths = merge_gate.changed_paths(".github/workflows/ci.yml.bak\t.github/workflows/ci.yml\nsrc/a.py\t\n")
        self.assertEqual(paths, [".github/workflows/ci.yml.bak", ".github/workflows/ci.yml", "src/a.py"])
        self.assertTrue(run(files=("moved/ci.yml",) + tuple(merge_gate.changed_paths("moved/ci.yml\t.github/workflows/ci.yml\n"))))

    def test_protected_folder_under_any_parent_blocks(self):
        for path in ("packages/app/infra/main.tf", "svc/deploy/x.yaml", "a/b/docs/adr/0003.md", "pkg/.codex/config.toml"):
            self.assertTrue(run(files=("src/a.py", path)), path)
        self.assertEqual(run(files=("src/infrastructure/a.py",)), [])

    def test_required_check_must_be_present_and_successful(self):
        body = "text\n" + HIGH + "\n"
        self.assertEqual(evaluate(body, HEAD, ["a.py"], GREEN, required=("test",)), [])
        for checks in (GREEN, [{"name": "test", "state": "SKIPPED"}], [{"name": "test", "state": "NEUTRAL"}]):
            self.assertTrue(evaluate(body, HEAD, ["a.py"], checks + [{"name": "lint", "state": "SUCCESS"}], required=("test", "build")))
        self.assertTrue(evaluate(body, HEAD, ["a.py"], [{"name": "test", "state": "SKIPPED"}], required=("test",)))

    def test_same_named_runs_cannot_mask_each_other(self):
        body = "text\n" + HIGH + "\n"
        ok, skipped = {"name": "test", "state": "SUCCESS"}, {"name": "test", "state": "SKIPPED"}
        self.assertTrue(evaluate(body, HEAD, ["a.py"], [skipped, ok], required=("test",)))
        self.assertTrue(evaluate(body, HEAD, ["a.py"], [ok, skipped], required=("test",)))

    def edits(self, *editors, author="dev", total=None, edited=None):
        nodes = [{"editor": e and {"login": e}} for e in editors]
        return {"data": {"repository": {"pullRequest": {"author": author and {"login": author},
            "lastEditedAt": edited, "userContentEdits": {
            "totalCount": len(nodes) if total is None else total, "nodes": nodes}}}}}

    def test_body_edited_by_another_account_blocks(self):
        same = {"headRefOid": HEAD, "baseRefName": "main"}
        for answer in (self.edits(), self.edits("dev"), self.edits("Dev", "O")):  # never edited, author, owner of o/r
            self.assertEqual(self.run_main(same, edits=answer), 0, answer)
        for answer in (self.edits("dev", "mallory"), self.edits("mallory", "dev"), self.edits("dev", None),
                       self.edits("dev", total=101), self.edits(author=None), self.edits(edited="2026-12-21T00:00:00Z"),
                       {"data": {"repository": {"pullRequest": None}}}, {}):
            self.assertEqual(self.run_main(same, edits=answer), 1, answer)

    def run_main(self, again, argv=("--require", "test"), edits=None):
        pr = {"body": "text\n" + HIGH + "\n", "headRefOid": HEAD, "baseRefName": "main",
              "statusCheckRollup": [{"name": "test", "conclusion": "SUCCESS"}]}
        listing = mock.Mock(returncode=0, stdout="src/a.py\t\n", stderr="")
        with mock.patch.object(merge_gate, "gh_json", side_effect=[pr, self.edits() if edits is None else edits, again]), \
                mock.patch.object(merge_gate.subprocess, "run", return_value=listing), \
                mock.patch.object(sys, "argv", ["gate", "--repo", "o/r", "--pr", "1", *argv]), \
                contextlib.redirect_stderr(io.StringIO()), contextlib.redirect_stdout(io.StringIO()):
            return merge_gate.main()

    def test_head_or_base_moving_during_the_read_blocks(self):
        self.assertEqual(self.run_main({"headRefOid": HEAD, "baseRefName": "main"}), 0)
        self.assertEqual(self.run_main({"headRefOid": "bbb", "baseRefName": "main"}), 1)
        self.assertEqual(self.run_main({"headRefOid": HEAD, "baseRefName": "release"}), 1)
        self.assertEqual(self.run_main({"headRefOid": HEAD}), 1)

    def test_gate_without_required_checks_is_refused(self):
        with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
            self.run_main({"headRefOid": HEAD, "baseRefName": "main"}, argv=())


if __name__ == "__main__":
    unittest.main()
