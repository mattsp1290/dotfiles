"""Behavior checks against real disposable Git repositories; no agent calls."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

import repository_state as state


class RepositoryStateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name).resolve()
        self.git("init", "-q")
        self.git("config", "core.excludesFile", "/dev/null")
        (self.root / "tracked.txt").write_text("initial")
        (self.root / ".gitignore").write_text("cache/\n")
        self.git("add", ".")
        self.git("commit", "-qm", "fixture")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root),
                               "-c", "core.hooksPath=/dev/null", "-c", "commit.gpgsign=false",
                               "-c", "user.name=Fixture", "-c", "user.email=fixture@example.com",
                               *args], check=True, capture_output=True).stdout

    def test_unchanged_dirty_tree_and_ignored_build_outputs(self):
        (self.root / "tracked.txt").write_text("preexisting dirty work")
        (self.root / "untracked.txt").write_text("preexisting new work")
        before = state.snapshot(self.root)
        (self.root / "cache").mkdir()
        (self.root / "cache/output").write_text("test output")
        self.assertTrue(state.compare(before, state.snapshot(self.root))["unchanged"])

    def test_edits_to_already_dirty_and_untracked_files_are_detected(self):
        (self.root / "tracked.txt").write_text("dirty")
        (self.root / "untracked.txt").write_text("new")
        before = state.snapshot(self.root)
        old_status = self.git("status", "--porcelain")
        (self.root / "tracked.txt").write_text("another edit")
        (self.root / "untracked.txt").write_text("another new edit")
        self.assertEqual(old_status, self.git("status", "--porcelain"))
        result = state.compare(before, state.snapshot(self.root))
        self.assertEqual(result["changed_paths"], ["tracked.txt", "untracked.txt"])

    def test_index_change_detected_with_unchanged_worktree(self):
        (self.root / "tracked.txt").write_text("dirty")
        before = state.snapshot(self.root)
        self.git("add", "tracked.txt")
        result = state.compare(before, state.snapshot(self.root))
        self.assertEqual(result["changed_paths"], [])
        self.assertEqual(result["changed_fields"], ["index_sha256"])

    def test_branch_and_head_changes_are_detected(self):
        before = state.snapshot(self.root)
        self.git("checkout", "-qb", "agent-branch")
        self.git("commit", "--allow-empty", "-qm", "agent commit")
        result = state.compare(before, state.snapshot(self.root))
        self.assertEqual(result["changed_fields"], ["head", "branch"])
        self.git("checkout", "--detach", "-q")
        self.assertIsNone(state.snapshot(self.root)["branch"])

    def test_deleted_renamed_symlink_and_executable_files(self):
        link = self.root / "link"
        link.symlink_to("tracked.txt")
        before = state.snapshot(self.root)
        (self.root / "tracked.txt").rename(self.root / "renamed.txt")
        (self.root / "renamed.txt").chmod(0o755)
        link.unlink()
        link.symlink_to("renamed.txt")
        result = state.compare(before, state.snapshot(self.root))
        self.assertEqual(result["changed_paths"], ["link", "renamed.txt", "tracked.txt"])

    def test_executable_bit_change_is_detected_without_content_change(self):
        before = state.snapshot(self.root)
        (self.root / "tracked.txt").chmod(0o755)
        result = state.compare(before, state.snapshot(self.root))
        self.assertEqual(result["changed_paths"], ["tracked.txt"])

    def test_submodule_dirty_contents_are_detected(self):
        with tempfile.TemporaryDirectory() as temp:
            origin = Path(temp)
            subprocess.run(["git", "clone", "-q", str(self.root), str(origin / "child")],
                           check=True, capture_output=True)
            self.git("-c", "protocol.file.allow=always", "submodule", "add", "-q",
                     str(origin / "child"), "module")
            self.git("commit", "-qm", "add submodule")
            before = state.snapshot(self.root)
            (self.root / "module/tracked.txt").write_text("changed by reviewer")
            self.assertEqual(state.compare(before, state.snapshot(self.root))["changed_paths"], ["module"])

    def test_only_declared_artifact_directory_is_excluded(self):
        artifacts = self.root / "reviews/run"
        artifacts.mkdir(parents=True)
        before = state.snapshot(self.root, [artifacts])
        (artifacts / "report.md").write_text("report")
        self.assertTrue(state.compare(before, state.snapshot(self.root, [artifacts]))["unchanged"])
        (artifacts.parent / "other-report.md").write_text("unexpected")
        result = state.compare(before, state.snapshot(self.root, [artifacts]))
        self.assertEqual(result["changed_paths"], ["reviews/other-report.md"])
        with self.assertRaises(ValueError):
            state.snapshot(self.root, [self.root])

    def test_symlinked_parent_paths_match_checkout_artifact_paths(self):
        with tempfile.TemporaryDirectory() as temp:
            alias = Path(temp) / "repo"
            alias.symlink_to(self.root, target_is_directory=True)
            artifacts = alias / "output"
            artifacts.mkdir()
            before = state.snapshot(alias, [artifacts])
            (artifacts / "report.md").write_text("report")
            self.assertTrue(state.compare(before, state.snapshot(alias, [artifacts]))["unchanged"])

    def test_verification_error_is_saved_as_failure(self):
        before = state.snapshot(self.root)
        self.git("symbolic-ref", "HEAD", "refs/heads/missing")
        report = self.root / "verification.json"
        result = state.verify(before, report)
        self.assertFalse(result["unchanged"])
        self.assertIn("error", json.loads(report.read_text()))

    def test_native_agent_snapshot_and_verify_commands(self):
        with tempfile.TemporaryDirectory() as temp:
            before = Path(temp) / "before.json"
            report = Path(temp) / "verification.json"
            subprocess.run([sys.executable, state.__file__, "snapshot", "--repo", str(self.root),
                            "--out", str(before)], check=True, capture_output=True)
            (self.root / "new.txt").write_text("agent addition")
            run = subprocess.run([sys.executable, state.__file__, "verify", "--before", str(before),
                                  "--out", str(report)], capture_output=True)
            self.assertEqual(run.returncode, 1)
            self.assertEqual(json.loads(report.read_text())["changed_paths"], ["new.txt"])


if __name__ == "__main__":
    unittest.main()
